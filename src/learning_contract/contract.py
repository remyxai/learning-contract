#!/usr/bin/env python3
"""Learning Contract — capture, integrity, and replay.

The smallest viable relational store: one JSONL file per record type plus a
manifest, in a single directory. stdlib-only. Every operation validates
against schema.SCHEMAS and maintains these acceptance criteria:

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


# Fields that constitute a knowledge claim's CAPTURE IDENTITY — kept in
# exact agreement with the producer (investigate's claim_capture_identity):
# same field set, same None->"" normalization, source references compared
# ORDER-INDEPENDENTLY (the producer sorts them before hashing). A
# duplicate_of edge is valid only when every one of these agrees with the
# target — same wording alone is not the same claim, and neither is a
# different scope or category.
_CAPTURE_IDENTITY_FIELDS = (
    "statement",
    "knowledge_type",
    "category",
    "established_scope",
    "claim_scope",
    "applicability_conditions",
    "exclusion_conditions",
    "source_evidence_refs",
)


def _capture_identity_field(rec: dict, field: str):
    """One identity field under producer normalization. Source-reference
    lists are sorted (order is not identity); absent optionals are ""."""
    value = rec.get(field)
    if field == "source_evidence_refs" and isinstance(value, list):
        return sorted(str(r) for r in value)
    return value if value is not None else ""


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

    # Lifecycle back-edges that retire a record from the active knowledge
    # set while keeping it historically inspectable via all()/get().
    LIFECYCLE_EDGES = ("superseded_by", "duplicate_of")

    def is_active(record: dict) -> bool:
        """True when no lifecycle edge retires this record.

        The producer-consumer contract for claim lifecycle: superseded_by
        (explicit correction) and duplicate_of (deterministic re-capture of
        the same claim identity) both remove a record from the ACTIVE set.
        Neither deletes it — the history stays inspectable. duplicate_of
        never implies independent corroboration: it marks re-recorded
        copies, and claims with distinct provenance remain distinct
        records (and distinct active findings).
        """
        return not any(record.get(e) for e in Contract.LIFECYCLE_EDGES)

    is_active = staticmethod(is_active)

    def active(self, rtype: str) -> list:
        """Records of `rtype` with no lifecycle edge — the live view.

        Standalone consumers that must not re-derive lifecycle policy (the
        duplicate-capture interoperability requirement) read this instead of
        all(): two historically duplicated claims produce exactly one
        active finding here, with the duplicate still reachable via
        get()/all() for audit.
        """
        return [rec for rec in self.all(rtype) if self.is_active(rec)]

    def active_claims(self) -> list:
        """active("knowledge_claim") — the common case, named for readers."""
        return self.active("knowledge_claim")

    # ------------------------------------------------------------------
    # acceptance criteria
    # ------------------------------------------------------------------
    def validate(self) -> list:
        """Referential integrity + schema re-validation across all records.

        KnowledgeApplication claim-version consistency is enforced per
        record by `_check_refs`, not here.
        """
        problems = []
        for rtype in RECORD_TYPES:
            for rid, rec in self._load(rtype).items():
                problems += [f"{rtype}/{rid}: {v}" for v in validate_record(rec)]
                problems += self._check_refs(rtype, rec)
        return problems

    def diagnostics(self) -> list:
        """Implementation-specific, non-normative diagnostics.

        Unlike :meth:`validate`, these are NOT schema-conformance failures:
        the JSON Schemas permit any non-empty string id, so a store with
        these characteristics remains spec-compliant. Diagnostics flag
        shapes that are known to be fragile in practice (found in a real
        campaign store: an id containing whitespace fragmented evidence
        chains while passing every normative check). Never mutate records
        to silence a diagnostic — rename explicitly with a repair note.
        """
        notes = []
        for rtype in RECORD_TYPES:
            for rid, rec in self._load(rtype).items():
                if not isinstance(rid, str) or not rid:
                    continue
                if rid != rid.strip() or any(c.isspace() for c in rid):
                    notes.append(
                        f"{rtype}/{rid}: id-format diagnostic (non-normative): "
                        "id contains leading/trailing/certain whitespace; "
                        "cross-references remain spec-compliant but are "
                        "fragile in tooling that splits or trims identifiers")
        return notes

    # Explicit reference specification per record type and field.
    # Each entry maps (record_type, field) -> target_type or None.
    # None means the reference is external (investigation_id) or resolves
    # dynamically (evidence_known -> observation OR evidence).
    REFERENCE_SPEC = {
        # DecisionPoint
        ("decision_point", "investigation_id"): None,  # external
        ("decision_point", "evidence_known"): "observation_or_evidence",
        ("decision_point", "eligible_actions"): "intervention",
        ("decision_point", "selected_action"): "intervention",
        # Intervention
        ("intervention", "investigation_id"): None,
        ("intervention", "governing_design"): "committed_evidence",
        ("intervention", "decision_point_id"): "decision_point",
        # Observation
        ("observation", "investigation_id"): None,
        ("observation", "intervention_id"): "intervention",
        # KnowledgeClaim
        ("knowledge_claim", "source_evidence_refs"): "observation_or_evidence",
        ("knowledge_claim", "supersedes"): "knowledge_claim",
        # duplicate_of: explicit lifecycle-reference contract. The
        # producer (investigate's reconcile/export) marks a
        # re-recorded copy of an already-captured claim; the target must
        # exist in the contract. Semantics: duplicate_of retires a record
        # from the ACTIVE set while keeping it historically inspectable.
        # Distinct provenance (different source refs, applicability or
        # scope) is NEVER folded into this marker — deterministic capture
        # identity only, so it never implies independent corroboration.
        ("knowledge_claim", "duplicate_of"): "knowledge_claim",
        # KnowledgeApplication
        ("knowledge_application", "knowledge_claim_id"): "knowledge_claim",
        ("knowledge_application", "target_decision_id"): "decision_point",
        # Outcome
        ("outcome", "investigation_id"): None,
        ("outcome", "decision_point_id"): "decision_point",
        ("outcome", "intervention_id"): "intervention",
        # Adjudication — subject_id resolves by subject_type
        ("adjudication", "subject_id"): "typed_subject",
        ("adjudication", "supporting_evidence_refs"): "observation_or_evidence",
        # EvidenceValidity
        ("evidence_validity", "evidence_ref"): "observation_or_evidence",
        # Evidence
        ("evidence", "investigation_id"): None,
        ("evidence", "superseded_by"): "evidence",
    }

    def _check_refs(self, rtype: str, rec: dict) -> list:
        problems = []
        for field in SCHEMAS[rtype]:
            key = (rtype, field)
            if key not in self.REFERENCE_SPEC:
                continue
            target_kind = self.REFERENCE_SPEC[key]
            if target_kind is None:
                continue  # external reference, not validated within contract
            value = rec.get(field)
            if value is None or _is_unknown(value):
                continue
            refs = [value] if isinstance(value, str) else (value if isinstance(value, list) else [])
            for vid in refs:
                # Unknown markers may appear INSIDE list-typed reference
                # fields (e.g. decision_point.evidence_known = [{"status":
                # "no_evidence_registered"}] when a decision preceded any
                # committed design). Skip ONLY well-formed markers — a
                # proper unknown marker is a dict carrying "status".
                # Anything else that is not a string (ints, marker-less
                # dicts, None) is a MALFORMED reference and is reported,
                # never silently skipped.
                if isinstance(vid, dict):
                    if _is_unknown(vid):
                        continue
                    problems.append(
                        f"{rtype}/{rec['id']}: malformed {field} entry "
                        f"(dict without 'status'): {vid!r}")
                    continue
                if vid is None:
                    continue  # entry-level absence, not malformed
                if not isinstance(vid, str):
                    problems.append(
                        f"{rtype}/{rec['id']}: malformed {field} entry "
                        f"(non-string id): {vid!r}")
                    continue
                if target_kind == "observation_or_evidence":
                    if self._resolve_ref(vid) is None:
                        problems.append(f"{rtype}/{rec['id']}: dangling {field} -> {vid}")
                elif target_kind == "committed_evidence":
                    problems += self._check_committed_design(rec, vid)
                elif target_kind == "typed_subject":
                    # Adjudication subject_id resolves by subject_type
                    stype = rec.get("subject_type")
                    if stype and self.get(stype, vid) is None:
                        problems.append(f"{rtype}/{rec['id']}: dangling {field} -> {stype}/{vid}")
                else:
                    if self.get(target_kind, vid) is None:
                        problems.append(f"{rtype}/{rec['id']}: dangling {field} -> {target_kind}/{vid}")
        # Lifecycle back-edges within the same type (not in REFERENCE_SPEC
        # for most types): superseded_by everywhere it appears, duplicate_of
        # defensively for types beyond knowledge_claim where it is specified.
        for edge in ("superseded_by", "duplicate_of"):
            target = rec.get(edge)
            if target and not _is_unknown(target) and (rtype, edge) not in self.REFERENCE_SPEC:
                if self.get(rtype, target) is None:
                    problems.append(f"{rtype}/{rec['id']}: dangling {edge} -> {rtype}/{target}")
        # duplicate_of integrity (hardening): a
        # duplicate is a re-capture of the SAME claim — the target must be
        # another record, materially the same capture, and the edge chain
        # must terminate (no cycles).
        if rtype == "knowledge_claim":
            dup = rec.get("duplicate_of")
            if dup and not _is_unknown(dup) and isinstance(dup, str):
                target_rec = self.get("knowledge_claim", dup)
                if target_rec is not None:
                    if dup == rec.get("id"):
                        problems.append(
                            f"knowledge_claim/{rec['id']}: self-referencing "
                            f"duplicate_of -> {dup}")
                    else:
                        # The documented capture identity: two claims are
                        # the same capture only when ALL of these agree.
                        # Checking just statement/knowledge_type let an
                        # identically-worded claim with different evidence,
                        # applicability or exclusions be marked a duplicate —
                        # suppressing a legitimately distinct finding.
                        mismatched = [
                            f for f in _CAPTURE_IDENTITY_FIELDS
                            if (_capture_identity_field(target_rec, f)
                                != _capture_identity_field(rec, f))
                        ]
                        if mismatched:
                            problems.append(
                                f"knowledge_claim/{rec['id']}: duplicate_of "
                                f"target {dup} is a materially different "
                                f"claim ({'/'.join(mismatched)} mismatch) — "
                                "duplicates are re-captures of the SAME "
                                "claim; distinct provenance, applicability "
                                "or exclusions belong in a distinct claim")
                        else:
                            seen = {rec.get("id")}
                            cur = target_rec
                            while cur is not None:
                                cid = cur.get("id")
                                if cid in seen:
                                    problems.append(
                                        f"knowledge_claim/{rec['id']}: "
                                        f"duplicate_of cycle through {cid}")
                                    break
                                seen.add(cid)
                                nxt = cur.get("duplicate_of")
                                cur = (self.get("knowledge_claim", nxt)
                                       if nxt else None)
        # Claim-version validation for KnowledgeApplication
        if rtype == "knowledge_application":
            claim_id = rec.get("knowledge_claim_id")
            claim_ver = rec.get("knowledge_claim_version")
            if claim_id and claim_ver:
                claim = self.get("knowledge_claim", claim_id)
                if claim and str(claim.get("version")) != str(claim_ver):
                    problems.append(
                        f"{rtype}/{rec['id']}: knowledge_claim_version "
                        f"{claim_ver!r} does not match claim {claim_id}'s "
                        f"version {claim.get('version')!r}")
        return problems

    def _check_committed_design(self, rec: dict, design_id: str) -> list:
        """Validate governing_design: must be a committed design_document
        whose commitment precedes the governed record."""
        problems = []
        ev = self.get("evidence", design_id)
        if ev is None:
            problems.append(f"{rec.get('record_type')}/{rec['id']}: governing_design -> {design_id} not found in evidence")
            return problems
        if ev.get("kind") != "design_document":
            problems.append(f"{rec.get('record_type')}/{rec['id']}: governing_design -> {design_id} is kind '{ev.get('kind')}', not design_document")
        if ev.get("event") != "committed":
            problems.append(f"{rec.get('record_type')}/{rec['id']}: governing_design -> {design_id} event is '{ev.get('event')}', not committed")
        # temporal precedence: commitment must precede governed record
        commit_time = ev.get("registered_at", "")
        rec_time = rec.get("created_at", rec.get("registered_at", ""))
        if not commit_time:
            problems.append(f"{rec.get('record_type')}/{rec['id']}: governing_design -> {design_id} has no registered_at (commitment timing required)")
        elif not rec_time:
            problems.append(f"{rec.get('record_type')}/{rec['id']}: governed record has no created_at (temporal check requires a timestamp)")
        elif commit_time > rec_time:
            problems.append(f"{rec.get('record_type')}/{rec['id']}: governing_design commitment ({commit_time}) post-dates governed record ({rec_time})")
        return problems

    def _resolve_ref(self, rid: str) -> Optional[dict]:
        """Resolve a reference that may point to an observation OR evidence record."""
        obs = self.get("observation", rid)
        if obs is not None:
            return obs
        return self.get("evidence", rid)

    def decision_time_projection(self, decision_point_id: str) -> dict:
        """Temporal replay: reconstruct what was available at a DecisionPoint.

        Faithful historical reconstruction, not indiscriminate masking:
        - Evidence listed in evidence_known is included only if its timestamp
          precedes the decision (future evidence = temporal violation).
        - Eligible interventions are returned as they existed at decision time:
          if the intervention's created_at precedes the decision AND it was
          already executed (execution results predate the decision), those
          results are PRESERVED — they were genuinely known. Otherwise,
          actual_result, actual_cost and execution_status are replaced with
          {"status": "not_yet"} markers.
        - Other intervention fields (name, purpose, fidelity) are always
          included — they describe the candidate, not its outcome.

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
            rec_time = rec.get("created_at", rec.get("registered_at", ""))
            if rec_time and rec_time > dp_time:
                evidence.append({"id": oid,
                                "error": "TEMPORAL VIOLATION: evidence post-dates decision"})
                continue
            evidence.append(rec)
        eligible = []
        actions = dp.get("eligible_actions", [])
        if _is_unknown(actions):
            eligible = [actions]  # preserve the unknown marker
        else:
            for iid in actions:
                iv = self.get("intervention", iid)
                if iv is None:
                    eligible.append({"id": iid, "error": "dangling intervention reference"})
                else:
                    iv_at_decision = dict(iv)
                    outcome_time = iv.get("outcome_available_at") or iv.get("created_at", "")
                    outcome_known = (outcome_time and outcome_time <= dp_time
                                     and iv.get("execution_status") == "executed")
                    if not outcome_known:
                        for field in ("actual_result", "actual_cost",
                                      "execution_status"):
                            val = iv_at_decision.get(field)
                            if val is not None and not _is_unknown(val):
                                iv_at_decision[field] = {"status": "not_yet"}
                    eligible.append(iv_at_decision)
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
