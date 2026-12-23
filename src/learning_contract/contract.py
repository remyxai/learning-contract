#!/usr/bin/env python3
"""Learning contract v2 — capture, integrity, and replay.

The smallest viable relational store: one JSONL file per record type plus a
manifest, in a single directory. stdlib-only. Every operation validates
against contract_schema.SCHEMAS and maintains the acceptance criteria from
the LC-1b preregistration:

  referential integrity  -> validate() checks every reference resolves
  temporal integrity      -> decision_time_projection() uses only pre-decision observations
  outcome integrity      -> interventions enforce UNKNOWN actual_result unless executed
  replay                 -> decision_time_projection() is deterministic and pure
  knowledge provenance   -> claims must reference observations
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from .schema import (
    RECORD_TYPES, SCHEMAS, UNKNOWN_STATUSES, validate_record,
)


def _is_unknown(value) -> bool:
    return isinstance(value, dict) and "status" in value


class ContractError(Exception):
    pass


class Contract:
    """A learning contract store. Create with a directory; records append."""

    def __init__(self, directory: Path, create: bool = False):
        self.dir = Path(directory)
        if create:
            self.dir.mkdir(parents=True, exist_ok=True)
        if not self.dir.is_dir():
            raise ContractError(f"not a contract directory: {self.dir}")
        self._cache: dict[str, dict[str, dict]] = {t: {} for t in RECORD_TYPES}

    # ------------------------------------------------------------------
    # storage
    # ------------------------------------------------------------------
    def _path(self, rtype: str) -> Path:
        return self.dir / f"{rtype}s.jsonl"

    def _load(self, rtype: str) -> dict:
        if not self._cache.get(rtype):
            path = self._path(rtype)
            records = {}
            if path.exists():
                for line in path.read_text().splitlines():
                    if line.strip():
                        rec = json.loads(line)
                        records[rec["id"]] = rec
            self._cache[rtype] = records
        return self._cache[rtype]

    def _append(self, rtype: str, record: dict) -> None:
        violations = validate_record(record)
        if violations:
            raise ContractError(f"invalid {rtype}: {violations}")
        existing = self._load(rtype)
        if record["id"] in existing:
            raise ContractError(f"duplicate id: {record['id']}")
        with self._path(rtype).open("a") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
        self._cache[rtype][record["id"]] = record

    # ------------------------------------------------------------------
    # typed adders (keyword args map to schema fields)
    # ------------------------------------------------------------------
    def add(self, rtype: str, **fields) -> str:
        record = {"record_type": rtype, **fields}
        self._append(rtype, record)
        return record["id"]

    def add_intervention(self, **fields) -> str:
        """Enforces outcome integrity: actual_result is UNKNOWN unless executed."""
        status = fields.get("execution_status")
        if status != "executed" and not _is_unknown(fields.get("actual_result")):
            fields["actual_result"] = {"status": "unknown"}
        return self.add("intervention", **fields)

    # ------------------------------------------------------------------
    # lookups
    # ------------------------------------------------------------------
    def get(self, rtype: str, rid: str) -> Optional[dict]:
        return self._load(rtype).get(rid)

    def all(self, rtype: str) -> list:
        return list(self._load(rtype).values())

    # ------------------------------------------------------------------
    # acceptance criteria
    # ------------------------------------------------------------------
    def validate(self) -> list:
        """Referential integrity + schema re-validation across all records."""
        problems = []
        for rtype in RECORD_TYPES:
            for rid, rec in self._load(rtype).items():
                problems += [f"{rtype}/{rid}: {v}" for v in validate_record(rec)]
                problems += self._check_refs(rtype, rec)
        return problems

    def _check_refs(self, rtype: str, rec: dict) -> list:
        problems = []
        for field in SCHEMAS[rtype]:
            if not field.endswith(("_id", "_ids", "_refs")) and field not in (
                    "source_evidence_refs", "supporting_evidence_refs",
                    "evidence_known", "eligible_actions", "evidence_ref",
                    "supersedes", "superseded_by", "selected_action"):
                continue
            value = rec.get(field)
            if value is None or _is_unknown(value):
                continue
            if isinstance(value, str):
                targets = [(value, self._target_type(field))]
            elif isinstance(value, list):
                targets = [(v, self._target_type(field)) for v in value]
            else:
                continue
            for vid, ttype in targets:
                if ttype and self.get(ttype, vid) is None:
                    problems.append(f"{rtype}/{rec['id']}: dangling {field} -> {ttype}/{vid}")
                elif ttype is None and vid and self._resolve_ref(vid) is None:
                    # dynamic resolution: check observation + evidence
                    problems.append(f"{rtype}/{rec['id']}: dangling {field} -> {vid} (not in observations or evidence)")
        return problems

    @staticmethod
    def _target_type(field: str) -> Optional[str]:
        mapping = {
            "investigation_id": None,  # investigations live outside this contract's scope
            "decision_point_id": "decision_point",
            "target_decision_id": "decision_point",
            "intervention_id": "intervention",
            "knowledge_claim_id": "knowledge_claim",
            "evidence_ref": None,  # may be observation OR evidence — resolved dynamically
            "superseded_by": None,  # type-dependent
            "supersedes": "knowledge_claim",
            "governing_design": "evidence",  # must resolve to a committed design_document
        }
        if field in ("evidence_known",):
            return None  # may be observation or evidence ids
        if field == "eligible_actions":
            return "intervention"
        if field == "selected_action":
            return "intervention"
        if field in ("source_evidence_refs", "supporting_evidence_refs"):
            return None  # may be observation or evidence ids
        return mapping.get(field)

    def _resolve_ref(self, rid: str) -> Optional[dict]:
        """Resolve a reference that may point to an observation OR evidence record."""
        obs = self.get("observation", rid)
        if obs is not None:
            return obs
        return self.get("evidence", rid)

    def decision_time_projection(self, decision_point_id: str) -> dict:
        """Temporal replay: everything the deciding agent could see at that DP.

        Only observations with created_at <= the DP's created_at, filtered
        further by the DP's own evidence_known list (which is authoritative —
        an observation may exist but not yet have been consulted).
        Deterministic and pure: identical inputs produce identical output.
        """
        dp = self.get("decision_point", decision_point_id)
        if dp is None:
            raise ContractError(f"no decision point: {decision_point_id}")
        dp_time = dp["created_at"]
        evidence = []
        for oid in dp.get("evidence_known", []):
            rec = self._resolve_ref(oid)
            if rec is None:
                evidence.append({"id": oid, "error": "dangling evidence reference"})
                continue
            if rec.get("created_at", rec.get("registered_at", "")) > dp_time:
                evidence.append({"id": oid,
                                "error": "TEMPORAL VIOLATION: evidence post-dates decision"})
                continue
            evidence.append(rec)
        eligible = []
        for iid in dp.get("eligible_actions", []):
            iv = self.get("intervention", iid)
            eligible.append(iv if iv else {"id": iid, "error": "dangling intervention reference"})
        return {
            "decision_point_id": decision_point_id,
            "objective": dp["objective"],
            "evidence_at_decision_time": evidence,
            "uncertainty_summary": dp["uncertainty_summary"],
            "eligible_actions": eligible,
            "selection_rationale": dp.get("selection_rationale"),
            "created_at": dp_time,
        }

    def learning_eligibility(self) -> dict:
        """The three-task possibility audit, re-run against v2 records.

        T1: next investigation — needs decision points with pre-state + selected
            action per step (label = the DP's selected_action).
        T2: intervention outcome — needs interventions with predicted_outcome
            (input) and actual_result where executed (label), UNKNOWN where not.
        T3: finding applicability — needs knowledge_claims (input) +
            knowledge_applications with adjudicated_applicability (label).
        """
        dps = self.all("decision_point")
        ivs = self.all("intervention")
        claims = self.all("knowledge_claim")
        apps = self.all("knowledge_application")

        def frac(records, field):
            if not records:
                return 0.0
            hit = sum(1 for r in records
                      if r.get(field) not in (None, "", [], {})
                      and not _is_unknown(r.get(field)))
            return hit / len(records)

        t1_input = frac(dps, "evidence_known") if dps else 0.0
        t1_label = frac(dps, "selected_action") if dps else 0.0
        t2_input = frac(ivs, "predicted_outcome") if ivs else 0.0
        t2_executed = [i for i in ivs if i.get("execution_status") == "executed"]
        t2_label = frac(t2_executed, "actual_result") if t2_executed else 0.0
        t3_input = frac(claims, "applicability_conditions") if claims else 0.0
        t3_label = frac(apps, "adjudicated_applicability") if apps else 0.0

        def verdict(inp, lbl):
            if inp >= 0.6 and lbl >= 0.6:
                return "directly_supported"
            if inp > 0 or lbl > 0:
                return "partially_supported"
            return "unsupported"

        return {
            "T1_next_investigation": {
                "input_coverage": round(t1_input, 2), "label_coverage": round(t1_label, 2),
                "n_decision_points": len(dps),
                "verdict": verdict(t1_input, t1_label),
            },
            "T2_intervention_outcome": {
                "input_coverage": round(t2_input, 2), "label_coverage": round(t2_label, 2),
                "n_interventions": len(ivs), "n_executed": len(t2_executed),
                "unexecuted_stay_unknown": all(
                    _is_unknown(i.get("actual_result"))
                    for i in ivs if i.get("execution_status") != "executed"),
                "verdict": verdict(t2_input, t2_label),
            },
            "T3_finding_applicability": {
                "input_coverage": round(t3_input, 2), "label_coverage": round(t3_label, 2),
                "n_claims": len(claims), "n_applications": len(apps),
                "verdict": verdict(t3_input, t3_label),
            },
        }

    def manifest(self) -> dict:
        return {
            "format": "learning-contract/v0.1-alpha",
            "record_counts": {
                rtype: len(self._load(rtype)) for rtype in RECORD_TYPES
            },
        }
