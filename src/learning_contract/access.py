"""Read-only access operations for Learning Contract stores.

Five deterministic primitives for knowledge maintenance — no model calls,
no network access, no write operations.  Motivated by the MinHash R4 and
Garak G0/G3/G4 campaign findings (REMYX-430).

Ambiguity policy
~~~~~~~~~~~~~~~~
A record ID is **ambiguous** if it has conflicting content across stores
or duplicated entries within a single JSONL file.  All five operations
refuse to silently return ambiguous records:

- ``resolve()`` raises ``ConflictError``.
- ``dependents()`` excludes references originating from ambiguous sources.
- ``support()`` marks ambiguous records with ``{error: "ambiguous"}``.
- ``filter()`` excludes ambiguous records.
- ``validate()`` reports all ambiguities as errors.

Identical cross-store copies (same content) are acceptable and deduplicate
silently.  Conservative refusal is preferred over silent selection.

Usage::

    from learning_contract.access import StoreAccessor

    acc = StoreAccessor(Path("store_a"), Path("store_b"))
    rec  = acc.resolve("lc_kc_inv_minhash_hf02_13")
    deps = acc.dependents("lc_obs_inv_minhash_hf02_9")
    chain = acc.support("lc_kc_inv_minhash_hf02_13")
    hits = acc.filter("knowledge_claim", category="empirical")
    issues = acc.validate()
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Optional

from .contract import Contract, _is_unknown
from .schema import RECORD_TYPES, SCHEMAS, validate_record

_REFERENCE_SPEC = Contract.REFERENCE_SPEC

_PROVENANCE_RANK = {
    "directly_observed": 3,
    "tool_attested": 2,
    "actor_reported": 1,
}

_TARGET_TYPES = {
    "observation_or_evidence": ("observation", "evidence"),
    "intervention": ("intervention",),
    "decision_point": ("decision_point",),
    "knowledge_claim": ("knowledge_claim",),
    "evidence": ("evidence",),
    "committed_evidence": ("evidence",),
    "typed_subject": None,
}


class ConflictError(Exception):
    """Raised when an ambiguous record is accessed without resolution."""


class StoreAccessor:
    """Read-only access to one or more Learning Contract stores."""

    def __init__(self, *directories: Path):
        if not directories:
            raise ValueError("at least one store directory required")
        self._stores: list[tuple[Path, Contract]] = []
        self._records: dict[str, tuple[dict, Path, str]] = {}
        self._all_occurrences: dict[str, list[tuple[dict, Path, str]]] = {}
        self._reverse: dict[str, list[tuple[str, str, str]]] = {}
        self._superseded_by: dict[str, str] = {}

        # Central ambiguity set: IDs that no access path will silently return.
        self._ambiguous_ids: set[str] = set()
        # Raw JSONL duplicates (for validate reporting).
        self._raw_duplicates: list[tuple[Path, str, str]] = []

        for d in directories:
            d = Path(d)
            store = Contract(d)
            self._stores.append((d, store))
            self._scan_raw_duplicates(d)
            for rtype in RECORD_TYPES:
                for rec in store.all(rtype):
                    rid = rec["id"]
                    self._all_occurrences.setdefault(rid, []).append(
                        (rec, d, rtype))
                    if rid not in self._records:
                        self._records[rid] = (rec, d, rtype)
                    self._index_refs(rec, rtype)
                    self._track_supersession(rec)

        self._build_ambiguity_set()

    # ------------------------------------------------------------------
    # Init helpers
    # ------------------------------------------------------------------
    def _scan_raw_duplicates(self, store_dir: Path) -> None:
        for rtype in RECORD_TYPES:
            path = store_dir / f"{rtype}s.jsonl"
            if not path.exists():
                continue
            seen: set[str] = set()
            for line in path.read_text().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rid = json.loads(line).get("id", "")
                except json.JSONDecodeError:
                    continue
                if rid in seen:
                    self._raw_duplicates.append((store_dir, rtype, rid))
                    self._ambiguous_ids.add(rid)
                seen.add(rid)

    def _build_ambiguity_set(self) -> None:
        for rid, occs in self._all_occurrences.items():
            if len(occs) <= 1:
                continue
            canonical = json.dumps(occs[0][0], sort_keys=True)
            for rec, _p, _t in occs[1:]:
                if json.dumps(rec, sort_keys=True) != canonical:
                    self._ambiguous_ids.add(rid)
                    break

    def _track_supersession(self, rec: dict) -> None:
        rid = rec["id"]
        sup = rec.get("supersedes")
        if sup and isinstance(sup, str) and not _is_unknown(sup):
            self._superseded_by[sup] = rid
        sb = rec.get("superseded_by")
        if sb and isinstance(sb, str) and not _is_unknown(sb):
            self._superseded_by[rid] = sb

    def _index_refs(self, rec: dict, rtype: str) -> None:
        source_id = rec["id"]
        for (rt, field), tkind in _REFERENCE_SPEC.items():
            if rt != rtype or tkind is None:
                continue
            value = rec.get(field)
            if value is None or _is_unknown(value):
                continue
            for tid in (value if isinstance(value, list) else [value]):
                if isinstance(tid, str):
                    self._reverse.setdefault(tid, []).append(
                        (source_id, rtype, field))
        for attr in ("superseded_by", "supersedes"):
            v = rec.get(attr)
            if v and isinstance(v, str) and not _is_unknown(v):
                self._reverse.setdefault(v, []).append(
                    (source_id, rtype, attr))

    # ------------------------------------------------------------------
    # Central safe-access helper
    # ------------------------------------------------------------------
    def _safe_get(self, record_id: str) -> Optional[tuple[dict, str]]:
        """Return (deep_copy, record_type) or None.  Refuses ambiguous IDs."""
        if record_id in self._ambiguous_ids:
            return None  # caller decides how to report
        entry = self._records.get(record_id)
        if entry is None:
            return None
        return (copy.deepcopy(entry[0]), entry[2])

    def _is_ambiguous(self, record_id: str) -> bool:
        return record_id in self._ambiguous_ids

    # ------------------------------------------------------------------
    # P0: resolve
    # ------------------------------------------------------------------
    def resolve(self, record_id: str, *,
                record_type: Optional[str] = None,
                version: Optional[str] = None) -> Optional[dict]:
        """Resolve any record ID across all types and stores.

        Returns a deep copy, or None if not found.
        Raises ``ConflictError`` on ambiguous records (conflicting
        cross-store content or intra-store raw duplicates).
        """
        if record_id in self._ambiguous_ids:
            raise ConflictError(
                f"record {record_id!r} is ambiguous — conflicting content "
                f"across stores or duplicate raw entries")
        entry = self._records.get(record_id)
        if entry is None:
            return None
        rec, _path, rtype = entry
        if record_type is not None and rtype != record_type:
            return None
        if version is not None and str(rec.get("version", "")) != str(version):
            return None
        return copy.deepcopy(rec)

    def resolve_typed(self, record_id: str) -> Optional[tuple[dict, str, Path]]:
        """Resolve with type and store metadata.  Raises on ambiguity."""
        if record_id in self._ambiguous_ids:
            raise ConflictError(
                f"record {record_id!r} is ambiguous")
        entry = self._records.get(record_id)
        if entry is None:
            return None
        return (copy.deepcopy(entry[0]), entry[2], entry[1])

    # ------------------------------------------------------------------
    # P0: dependents
    # ------------------------------------------------------------------
    def dependents(self, record_id: str) -> list[dict]:
        """Find all records that reference *record_id*.

        Excludes references originating from ambiguous source records,
        since their reference targets may be incorrect.
        """
        raw = self._reverse.get(record_id, [])
        seen = set()
        results = []
        for source_id, source_type, field in raw:
            key = (source_id, field)
            if key in seen:
                continue
            seen.add(key)
            # Skip references from ambiguous sources.
            if source_id in self._ambiguous_ids:
                continue
            entry = self._records.get(source_id)
            results.append({
                "record_id": source_id,
                "record_type": source_type,
                "field": field,
                "store": str(entry[1]) if entry else "unknown",
            })
        return results

    # ------------------------------------------------------------------
    # P0: support
    # ------------------------------------------------------------------
    def support(self, claim_id: str) -> dict:
        """Traverse a knowledge claim's evidentiary basis.

        Only explicitly recorded references are traversed — this operation
        does not infer evidence relationships that aren't in the graph.

        Ambiguous records are reported as ``{id, error: "ambiguous"}``.
        Missing records as ``{id, error: "unresolved"}``.
        """
        claim = self._support_resolve(claim_id)
        if "error" in claim:
            return {"claim": claim, "observations": [],
                    "interventions": [], "evidence": [],
                    "evidence_validity": []}

        observations = []
        interventions = []
        evidence = []
        evidence_validity = []
        seen: set[str] = set()

        for ref_id in claim.get("source_evidence_refs", []):
            ref = self._support_resolve(ref_id)
            if "error" in ref:
                observations.append(ref)
                continue
            rtype = ref.get("record_type", "")
            if rtype == "observation" and ref_id not in seen:
                seen.add(ref_id)
                observations.append(ref)
                iv_id = ref.get("intervention_id")
                if iv_id and iv_id not in seen:
                    seen.add(iv_id)
                    iv = self._support_resolve(iv_id, expected_type="intervention")
                    if "error" not in iv:
                        interventions.append(iv)
                        gd = iv.get("governing_design")
                        if gd and gd not in seen:
                            seen.add(gd)
                            ev = self._support_resolve(gd, expected_type="evidence")
                            evidence.append(ev)
                    else:
                        interventions.append(iv)
            elif rtype == "evidence" and ref_id not in seen:
                seen.add(ref_id)
                evidence.append(ref)
            elif ref_id not in seen:
                # source_evidence_refs should only contain observations
                # or evidence.  Report the wrong type explicitly.
                seen.add(ref_id)
                observations.append({
                    "id": ref_id, "error": "wrong_type",
                    "detail": f"expected observation/evidence, got {rtype}"})

        # Evidence validity for resolved evidence and observations.
        resolved_ids = (
            {e["id"] for e in evidence if "error" not in e} |
            {o["id"] for o in observations if "error" not in o}
        )
        for _, store in self._stores:
            for evv in store.all("evidence_validity"):
                eid = evv["id"]
                if eid in seen or eid in self._ambiguous_ids:
                    continue
                if evv.get("evidence_ref") in resolved_ids:
                    seen.add(eid)
                    evidence_validity.append(copy.deepcopy(evv))

        return {"claim": claim, "observations": observations,
                "interventions": interventions, "evidence": evidence,
                "evidence_validity": evidence_validity}

    def _support_resolve(self, rid: str, *,
                         expected_type: Optional[str] = None) -> dict:
        """Resolve a record for support() traversal with diagnostics."""
        if rid in self._ambiguous_ids:
            return {"id": rid, "error": "ambiguous",
                    "detail": "conflicting content across stores"}
        entry = self._records.get(rid)
        if entry is None:
            return {"id": rid, "error": "unresolved"}
        rec, _path, rtype = entry
        if expected_type and rtype != expected_type:
            return {"id": rid, "error": "wrong_type",
                    "detail": f"expected {expected_type}, got {rtype}"}
        return copy.deepcopy(rec)

    # ------------------------------------------------------------------
    # P0: filter
    # ------------------------------------------------------------------
    def filter(self, record_type: str, *,
               include_superseded: bool = False,
               **criteria) -> list[dict]:
        """Filter records of a given type by field values.

        Ambiguous records (conflicting cross-store content or raw
        duplicates) are excluded.  RETIRED records — superseded OR
        marked duplicate_of — are excluded by default, matching
        Contract.active(); pass include_superseded=True for historical
        access to the full audit trail.
        """
        if record_type not in RECORD_TYPES:
            raise ValueError(f"unknown record_type: {record_type}")
        results = []
        seen = set()
        for rid, (rec, _path, rtype) in self._records.items():
            if rtype != record_type or rid in seen:
                continue
            seen.add(rid)
            if rid in self._ambiguous_ids:
                continue
            if not include_superseded:
                if (rec.get("superseded_by") or rec.get("duplicate_of")
                        or rid in self._superseded_by):
                    continue
            if self._matches(rec, criteria):
                results.append(copy.deepcopy(rec))
        return results

    @staticmethod
    def _matches(rec: dict, criteria: dict) -> bool:
        for key, expected in criteria.items():
            if key.endswith("__contains"):
                field = key[:-10]
                value = str(rec.get(field, ""))
                if expected.lower() not in value.lower():
                    return False
            elif key.endswith("__in"):
                if rec.get(key[:-4]) not in expected:
                    return False
            elif key.endswith("__not"):
                if rec.get(key[:-5]) == expected:
                    return False
            elif rec.get(key) != expected:
                return False
        return True

    # ------------------------------------------------------------------
    # P0: validate
    # ------------------------------------------------------------------
    def validate(self) -> list[dict]:
        """Structural integrity check across all stores.

        Preserves Contract's typed-reference validation semantics:
        target type, committed-design constraints (kind, event, temporal
        precedence, missing timestamps), typed adjudication subjects,
        same-type supersession, and version consistency.
        """
        issues: list[dict] = []

        # Raw JSONL duplicates.
        for store_path, rtype, rid in self._raw_duplicates:
            issues.append({
                "store": str(store_path), "record_type": rtype,
                "record_id": rid,
                "issue": f"duplicate ID in raw JSONL: {rtype}s.jsonl",
                "severity": "error"})

        # Cross-store conflicts.
        for rid in self._ambiguous_ids:
            if rid not in {d[2] for d in self._raw_duplicates}:
                occs = self._all_occurrences.get(rid, [])
                stores = [str(o[1]) for o in occs]
                issues.append({
                    "store": stores[0],
                    "record_type": occs[0][2] if occs else "unknown",
                    "record_id": rid,
                    "issue": f"cross-store conflict: {stores}",
                    "severity": "error"})

        for store_path, store in self._stores:
            sp = str(store_path)
            for rtype in RECORD_TYPES:
                for rec in store.all(rtype):
                    rid = rec["id"]
                    base = {"store": sp, "record_type": rtype,
                            "record_id": rid}

                    # Schema conformance.
                    for v in validate_record(rec):
                        issues.append({**base, "issue": v,
                                       "severity": "error"})

                    # Typed referential integrity.
                    issues += self._check_typed_refs(rec, rtype, base)

                    # Supersession acyclicity.
                    if rtype == "knowledge_claim":
                        chain: set[str] = set()
                        cur: Optional[str] = rid
                        while cur:
                            if cur in chain:
                                issues.append({
                                    **base,
                                    "issue": f"supersession cycle: {cur}",
                                    "severity": "error"})
                                break
                            chain.add(cur)
                            e = self._records.get(cur)
                            cur = e[0].get("supersedes") if e else None

                    # Same-type superseded_by.
                    sb = rec.get("superseded_by")
                    if sb and isinstance(sb, str) and not _is_unknown(sb):
                        target = self._records.get(sb)
                        if target is None:
                            issues.append({
                                **base,
                                "issue": f"dangling superseded_by: {sb}",
                                "severity": "error"})
                        elif target[2] != rtype:
                            issues.append({
                                **base,
                                "issue": (f"superseded_by {sb!r} resolves "
                                          f"to {target[2]}, not {rtype}"),
                                "severity": "error"})

                    # KnowledgeApplication version check.
                    if rtype == "knowledge_application":
                        cid = rec.get("knowledge_claim_id")
                        cver = rec.get("knowledge_claim_version")
                        if cid and cver:
                            ce = self._records.get(cid)
                            if ce:
                                av = ce[0].get("version")
                                if str(av) != str(cver):
                                    issues.append({
                                        **base,
                                        "issue": (
                                            f"version mismatch: {cid} "
                                            f"v{cver!r} vs v{av!r}"),
                                        "severity": "error"})

                    # Provenance difference.
                    if rtype == "observation":
                        self._check_provenance(rec, base, issues)

        return issues

    def _check_typed_refs(self, rec: dict, rtype: str,
                          base: dict) -> list[dict]:
        issues = []
        for (rt, field), tkind in _REFERENCE_SPEC.items():
            if rt != rtype or tkind is None:
                continue
            value = rec.get(field)
            if value is None or _is_unknown(value):
                continue
            for tid in (value if isinstance(value, list) else [value]):
                if not isinstance(tid, str):
                    continue
                target = self._records.get(tid)
                if target is None:
                    issues.append({
                        **base,
                        "issue": f"dangling reference: {field} -> {tid}",
                        "severity": "error"})
                    continue
                trec, _tp, trtype = target

                if tkind == "typed_subject":
                    exp = rec.get("subject_type")
                    if exp and trtype != exp:
                        issues.append({
                            **base,
                            "issue": (f"{field} -> {tid}: expected "
                                      f"{exp}, got {trtype}"),
                            "severity": "error"})

                elif tkind == "committed_evidence":
                    if trec.get("kind") != "design_document":
                        issues.append({
                            **base,
                            "issue": (f"{field} -> {tid}: expected "
                                      f"kind=design_document, "
                                      f"got {trec.get('kind')!r}"),
                            "severity": "error"})
                    if trec.get("event") != "committed":
                        issues.append({
                            **base,
                            "issue": (f"{field} -> {tid}: expected "
                                      f"event=committed, "
                                      f"got {trec.get('event')!r}"),
                            "severity": "error"})
                    ct = trec.get("registered_at", "")
                    rt_ = rec.get("created_at",
                                  rec.get("registered_at", ""))
                    if not ct:
                        issues.append({
                            **base,
                            "issue": (f"{field} -> {tid}: committed "
                                      f"design has no registered_at"),
                            "severity": "error"})
                    elif not rt_:
                        issues.append({
                            **base,
                            "issue": (f"{field} -> {tid}: governed "
                                      f"record has no created_at "
                                      f"(temporal check requires a "
                                      f"timestamp)"),
                            "severity": "error"})
                    elif ct > rt_:
                        issues.append({
                            **base,
                            "issue": (f"{field} -> {tid}: commitment "
                                      f"({ct}) post-dates record "
                                      f"({rt_})"),
                            "severity": "error"})

                else:
                    expected = _TARGET_TYPES.get(tkind)
                    if expected and trtype not in expected:
                        issues.append({
                            **base,
                            "issue": (f"{field} -> {tid}: expected "
                                      f"{'/'.join(expected)}, "
                                      f"got {trtype}"),
                            "severity": "error"})
        return issues

    def _check_provenance(self, rec: dict, base: dict,
                          issues: list[dict]) -> None:
        obs_prov = rec.get("provenance", "")
        iv_id = rec.get("intervention_id")
        if not iv_id:
            return
        iv_entry = self._records.get(iv_id)
        if not iv_entry:
            return
        iv_prov = iv_entry[0].get("execution_provenance", "")
        if (obs_prov and iv_prov
                and _PROVENANCE_RANK.get(obs_prov, 0)
                < _PROVENANCE_RANK.get(iv_prov, 0)):
            issues.append({
                **base,
                "issue": (f"provenance difference: observation "
                          f"'{obs_prov}' vs parent intervention "
                          f"'{iv_prov}' — may be legitimate or "
                          f"indicate a recording concern"),
                "severity": "warning"})

    # ------------------------------------------------------------------
    # P1: impact
    # ------------------------------------------------------------------
    def impact(self, record_id: str) -> dict:
        """Identify records potentially affected when *record_id* changes.

        Traverses the dependency graph outward from *record_id* to find
        all direct and transitive dependents: claims citing the
        observation, decisions applying those claims, etc.

        Returns::

            {
                "source": <record or {id, error}>,
                "direct": [{"record": ..., "via_field": ...}, ...],
                "transitive": [{"record": ..., "via_field": ...,
                                "path": [id, ...]}, ...],
                "remaining_support": {
                    claim_id: {
                        "within_affected": [ref_ids in the affected set],
                        "outside_affected": [ref_ids not in the affected set],
                        "unresolvable": [ref_ids that are ambiguous/missing],
                    }
                },
                "affected_decisions": [...],
                "completeness": "complete" | "partial",
                "excluded": [{"id": ..., "reason": ...}, ...],
            }

        **This operation identifies records requiring assessment.
        It does NOT determine whether those records are invalidated.**

        ``completeness`` is ``"partial"`` when any record in the
        traversal path is ambiguous, unresolved, or when the source
        itself is missing.  An unresolved source is partial because
        other records may still reference the missing ID.
        """
        excluded: list[dict] = []

        # Ambiguous source.
        if record_id in self._ambiguous_ids:
            return {
                "source": {"id": record_id, "error": "ambiguous"},
                "direct": [], "transitive": [],
                "remaining_support": {},
                "affected_decisions": [],
                "completeness": "partial",
                "excluded": [{"id": record_id, "reason": "ambiguous"}],
            }

        source_entry = self._records.get(record_id)

        # Unresolved source: partial — other records may reference it.
        # Still traverse reverse refs in case anything does.
        if source_entry is None:
            source_rec = {"id": record_id, "error": "unresolved"}
            excluded.append({"id": record_id, "reason": "unresolved_source"})
        else:
            source_rec = copy.deepcopy(source_entry[0])

        direct: list[dict] = []
        transitive: list[dict] = []
        affected_decisions: list[dict] = []
        visited: set[str] = {record_id}
        seen_decisions: set[str] = set()
        # Track all affected record IDs for remaining_support classification.
        affected_ids: set[str] = {record_id}

        # BFS outward through dependents.
        # Depth 0 = source; depth 1 = direct; depth 2+ = transitive.
        queue: list[tuple[str, int, list[str]]] = [(record_id, 0, [])]

        while queue:
            current_id, depth, path = queue.pop(0)
            deps = self._reverse.get(current_id, [])
            seen_edges: set[tuple[str, str]] = set()

            for dep_id, dep_type, field in deps:
                edge = (dep_id, field)
                if edge in seen_edges:
                    continue
                seen_edges.add(edge)

                # Cycle guard: source must not appear as its own dependent.
                if dep_id == record_id:
                    continue

                # Ambiguous dependent.
                if dep_id in self._ambiguous_ids:
                    if dep_id not in {e["id"] for e in excluded}:
                        excluded.append(
                            {"id": dep_id, "reason": "ambiguous"})
                    continue

                entry = self._records.get(dep_id)
                if entry is None:
                    if dep_id not in {e["id"] for e in excluded}:
                        excluded.append(
                            {"id": dep_id, "reason": "unresolved"})
                    continue

                dep_rec = copy.deepcopy(entry[0])
                dep_path = path + [current_id]

                # Classify: first encounter determines direct vs transitive.
                if dep_id not in visited:
                    visited.add(dep_id)
                    affected_ids.add(dep_id)
                    item = {
                        "record": dep_rec,
                        "via_field": field,
                        "path": dep_path,
                    }
                    if depth == 0:
                        direct.append(item)
                    else:
                        transitive.append(item)

                    # Collect affected decisions from multiple sources:
                    # 1. Decision points directly in evidence_known
                    if dep_type == "decision_point":
                        if dep_id not in seen_decisions:
                            seen_decisions.add(dep_id)
                            affected_decisions.append({
                                "decision_id": dep_id,
                                "decision": dep_rec,
                                "reached_via": field,
                                "via_record": current_id,
                            })

                    # 2. Decisions reached through knowledge_applications.
                    #    Enqueue the decision for further traversal (its
                    #    selected_action may reference interventions with
                    #    downstream observations).
                    if dep_type == "knowledge_application":
                        target_dp = dep_rec.get("target_decision_id")
                        if target_dp and target_dp not in seen_decisions:
                            if target_dp in self._ambiguous_ids:
                                excluded.append({
                                    "id": target_dp,
                                    "reason": "ambiguous_decision"})
                            else:
                                dp_entry = self._records.get(target_dp)
                                if dp_entry is None:
                                    excluded.append({
                                        "id": target_dp,
                                        "reason": "unresolved_decision"})
                                else:
                                    seen_decisions.add(target_dp)
                                    affected_decisions.append({
                                        "decision_id": target_dp,
                                        "decision": copy.deepcopy(
                                            dp_entry[0]),
                                        "applied_claim": dep_rec.get(
                                            "knowledge_claim_id"),
                                        "via_application": dep_id,
                                    })
                                    # Continue traversal through the
                                    # decision — its downstream work
                                    # may also be affected.
                                    if target_dp not in visited:
                                        visited.add(target_dp)
                                        affected_ids.add(target_dp)
                                        queue.append((
                                            target_dp, depth + 2,
                                            dep_path + [dep_id]))

                    # Continue BFS.
                    queue.append((dep_id, depth + 1, dep_path))

        # Remaining support: for ALL affected claims (direct + transitive),
        # classify each source_evidence_ref.
        remaining_support: dict[str, dict[str, list[str]]] = {}
        for item in direct + transitive:
            rec = item["record"]
            if rec.get("record_type") != "knowledge_claim":
                continue
            claim_id = rec["id"]
            refs = rec.get("source_evidence_refs", [])
            within: list[str] = []
            outside: list[str] = []
            unresolvable: list[str] = []
            for ref in refs:
                if ref in affected_ids:
                    within.append(ref)
                elif ref in self._ambiguous_ids:
                    unresolvable.append(ref)
                elif self._records.get(ref) is None:
                    unresolvable.append(ref)
                else:
                    outside.append(ref)
            remaining_support[claim_id] = {
                "within_affected": within,
                "outside_affected": outside,
                "unresolvable": unresolvable,
            }

        # Completeness: conservative — partial if anything prevented
        # full traversal or complete reference resolution.
        has_unresolvable_refs = any(
            rs.get("unresolvable")
            for rs in remaining_support.values()
        )
        # Raw JSONL duplicates may conceal dependency edges: an
        # overwritten record may have referenced different targets than
        # the surviving entry, preventing affected records from being
        # discovered.  Conservative: partial whenever duplicates exist
        # in any loaded store.
        has_concealed_edges = len(self._raw_duplicates) > 0
        if excluded or has_unresolvable_refs or has_concealed_edges:
            completeness = "partial"
            if has_unresolvable_refs:
                excluded.append({
                    "id": "_aggregate",
                    "reason": "unresolvable_supporting_references"})
            if has_concealed_edges:
                excluded.append({
                    "id": "_aggregate",
                    "reason": "raw_duplicates_may_conceal_edges"})
        else:
            completeness = "complete"

        return {
            "source": source_rec,
            "direct": direct,
            "transitive": transitive,
            "remaining_support": remaining_support,
            "affected_decisions": affected_decisions,
            "completeness": completeness,
            "excluded": excluded,
        }


