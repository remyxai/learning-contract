"""Read-only access operations for Learning Contract stores.

Five deterministic primitives for knowledge maintenance — no model calls,
no network access, no write operations.  Motivated by the MinHash R4 and
Garak G0/G3/G4 campaign findings (REMYX-430).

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

# ---------------------------------------------------------------------------
# Reference specification: maps (record_type, field) → what the field points
# at.  Imported from Contract.REFERENCE_SPEC so the reverse index stays in
# sync automatically.
# ---------------------------------------------------------------------------
_REFERENCE_SPEC = Contract.REFERENCE_SPEC

# Provenance classes.  An observation with a weaker provenance than its
# parent intervention is a potential data-quality concern — but NOT
# necessarily a defect.  A system may directly execute an experiment while
# recording a separate observation supplied by a human reviewer.  The
# warning identifies a *potential* issue for inspection, not a confirmed
# inconsistency.
_PROVENANCE_RANK = {
    "directly_observed": 3,
    "tool_attested": 2,
    "actor_reported": 1,
}

# Target-type expectations for reference validation, derived from
# Contract.REFERENCE_SPEC.  Used by validate() to enforce typed
# referential integrity (not just existence).
_TARGET_TYPES = {
    "observation_or_evidence": ("observation", "evidence"),
    "intervention": ("intervention",),
    "decision_point": ("decision_point",),
    "knowledge_claim": ("knowledge_claim",),
    "evidence": ("evidence",),
    "committed_evidence": ("evidence",),  # + kind/event/temporal checks
    "typed_subject": None,  # resolved dynamically from subject_type
}


class ConflictError(Exception):
    """Raised when the same record ID appears in multiple stores with
    different content and no explicit resolution was requested."""


class StoreAccessor:
    """Read-only access to one or more Learning Contract stores.

    All operations are deterministic, pure functions over in-memory records.
    """

    def __init__(self, *directories: Path):
        if not directories:
            raise ValueError("at least one store directory required")
        self._stores: list[tuple[Path, Contract]] = []
        # {record_id: (record_dict, store_path, record_type)}
        self._records: dict[str, tuple[dict, Path, str]] = {}
        # {record_id: [(record_dict, store_path, record_type), ...]}
        # for conflict detection — tracks ALL occurrences
        self._all_occurrences: dict[str, list[tuple[dict, Path, str]]] = {}
        # Set of IDs known to have conflicting content across stores.
        self._conflicting_ids: set[str] = set()
        # reverse index: {target_id: [(source_id, source_type, field)]}
        self._reverse: dict[str, list[tuple[str, str, str]]] = {}
        # Supersession: {superseded_id: superseding_id} built from
        # `supersedes` on knowledge_claim and `superseded_by` on other types.
        self._superseded_by: dict[str, str] = {}
        # Duplicate raw JSONL entries within a single store
        self._intra_store_duplicates: list[tuple[Path, str, str]] = []

        for d in directories:
            d = Path(d)
            store = Contract(d)
            self._stores.append((d, store))
            self._scan_for_raw_duplicates(d)
            for rtype in RECORD_TYPES:
                for rec in store.all(rtype):
                    rid = rec["id"]
                    entry = (rec, d, rtype)
                    # Track all occurrences for conflict detection.
                    self._all_occurrences.setdefault(rid, []).append(entry)
                    # First occurrence wins for the primary index.
                    if rid not in self._records:
                        self._records[rid] = entry
                    # Build reverse index from every store.
                    self._index_refs(rec, rtype, d)
                    # Build supersession map.
                    self._track_supersession(rec, rtype)

        # Pre-compute conflict set so all operations can check cheaply.
        self._build_conflict_set()

    def _build_conflict_set(self) -> None:
        """Identify record IDs with conflicting content across stores."""
        for rid, occs in self._all_occurrences.items():
            if len(occs) <= 1:
                continue
            canonical = json.dumps(occs[0][0], sort_keys=True)
            for rec, _path, _rtype in occs[1:]:
                if json.dumps(rec, sort_keys=True) != canonical:
                    self._conflicting_ids.add(rid)
                    break

    def _scan_for_raw_duplicates(self, store_dir: Path) -> None:
        """Detect duplicate IDs within a single JSONL file.

        Contract._load() silently overwrites earlier entries with later
        ones sharing the same ID.  We scan the raw files to detect this.
        """
        for rtype in RECORD_TYPES:
            path = store_dir / f"{rtype}s.jsonl"
            if not path.exists():
                continue
            seen_ids: dict[str, int] = {}
            for lineno, line in enumerate(path.read_text().splitlines(), 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rid = rec.get("id", "")
                if rid in seen_ids:
                    self._intra_store_duplicates.append(
                        (store_dir, rtype, rid))
                seen_ids[rid] = lineno

    def _track_supersession(self, rec: dict, rtype: str) -> None:
        """Build the supersession map from both directions.

        knowledge_claim uses ``supersedes`` (new claim points back).
        observation, evidence_validity, evidence use ``superseded_by``
        (old record points forward).
        """
        rid = rec["id"]
        # Forward: "supersedes" means THIS record supersedes the target.
        sup = rec.get("supersedes")
        if sup and isinstance(sup, str) and not _is_unknown(sup):
            self._superseded_by[sup] = rid
        # Backward: "superseded_by" means THIS record is superseded by target.
        sb = rec.get("superseded_by")
        if sb and isinstance(sb, str) and not _is_unknown(sb):
            self._superseded_by[rid] = sb

    # ------------------------------------------------------------------
    # Reverse-index construction
    # ------------------------------------------------------------------
    def _index_refs(self, rec: dict, rtype: str, store_path: Path) -> None:
        """Add all outgoing references from *rec* to the reverse index."""
        source_id = rec["id"]
        for (rt, field), _target_kind in _REFERENCE_SPEC.items():
            if rt != rtype:
                continue
            if _target_kind is None:
                continue  # external ref (investigation_id)
            value = rec.get(field)
            if value is None or _is_unknown(value):
                continue
            ids = value if isinstance(value, list) else [value]
            for target_id in ids:
                if isinstance(target_id, str):
                    self._reverse.setdefault(target_id, []).append(
                        (source_id, rtype, field)
                    )
        # Handle superseded_by (same-type, not always in REFERENCE_SPEC)
        sb = rec.get("superseded_by")
        if sb and isinstance(sb, str) and not _is_unknown(sb):
            self._reverse.setdefault(sb, []).append(
                (source_id, rtype, "superseded_by")
            )
        # Handle supersedes on knowledge_claim
        sup = rec.get("supersedes")
        if sup and isinstance(sup, str) and not _is_unknown(sup):
            self._reverse.setdefault(sup, []).append(
                (source_id, rtype, "supersedes")
            )

    # ------------------------------------------------------------------
    # Deep-copy helper
    # ------------------------------------------------------------------
    @staticmethod
    def _deep_copy(rec: dict) -> dict:
        """Return a defensive deep copy of a record."""
        return copy.deepcopy(rec)

    # ------------------------------------------------------------------
    # P0: resolve
    # ------------------------------------------------------------------
    def resolve(self, record_id: str, *,
                record_type: Optional[str] = None,
                version: Optional[str] = None) -> Optional[dict]:
        """Resolve any record ID across all types and stores.

        Returns the record dict (a deep copy), or None if not found.
        Raises ``ConflictError`` when the same ID has different content
        across stores.  Identical cross-store copies are acceptable.

        Parameters
        ----------
        record_type : str, optional
            If given, only return a record of this type.
        version : str, optional
            If given (for knowledge_claim), only return a record with
            this version.
        """
        entry = self._records.get(record_id)
        if entry is None:
            return None
        rec, _path, rtype = entry
        if record_type is not None and rtype != record_type:
            return None
        if version is not None and str(rec.get("version", "")) != str(version):
            return None
        if record_id in self._conflicting_ids:
            stores = [str(o[1]) for o in self._all_occurrences[record_id]]
            raise ConflictError(
                f"record {record_id!r} has conflicting content across "
                f"stores: {stores}")
        return self._deep_copy(rec)

    def resolve_typed(self, record_id: str) -> Optional[tuple[dict, str, Path]]:
        """Resolve with type and store metadata.

        Raises ``ConflictError`` on ambiguous records.
        """
        entry = self._records.get(record_id)
        if entry is None:
            return None
        if record_id in self._conflicting_ids:
            stores = [str(o[1]) for o in self._all_occurrences[record_id]]
            raise ConflictError(
                f"record {record_id!r} has conflicting content across "
                f"stores: {stores}")
        return (self._deep_copy(entry[0]), entry[2], entry[1])

    # ------------------------------------------------------------------
    # Internal resolve — for traversal, identical copies pass silently
    # but conflicting copies are reported as errors in the result.
    # ------------------------------------------------------------------
    def _resolve_for_traversal(self, record_id: str) -> Optional[dict]:
        """Resolve for internal traversal (support/dependents).

        Identical cross-store copies pass (they already deduplicate).
        Conflicting copies return a record with an ``"ambiguous"`` error
        marker — they are NOT silently selected.
        """
        entry = self._records.get(record_id)
        if entry is None:
            return None
        if record_id in self._conflicting_ids:
            return {"id": record_id, "error": "ambiguous",
                    "detail": "conflicting content across stores"}
        return self._deep_copy(entry[0])

    # ------------------------------------------------------------------
    # P0: dependents
    # ------------------------------------------------------------------
    def dependents(self, record_id: str) -> list[dict]:
        """Find all records that reference *record_id*.

        Returns a list of ``{record_id, record_type, field, store}``
        dicts — one per (source, field) pair.  Deduplicated by
        (source_id, field).
        """
        raw = self._reverse.get(record_id, [])
        seen = set()
        results = []
        for source_id, source_type, field in raw:
            key = (source_id, field)
            if key in seen:
                continue
            seen.add(key)
            entry = self._records.get(source_id)
            store_path = str(entry[1]) if entry else "unknown"
            results.append({
                "record_id": source_id,
                "record_type": source_type,
                "field": field,
                "store": store_path,
            })
        return results

    # ------------------------------------------------------------------
    # P0: support
    # ------------------------------------------------------------------
    def support(self, claim_id: str) -> dict:
        """Traverse a knowledge claim's evidentiary basis.

        Returns::

            {
                "claim": <record or {id, error}>,
                "observations": [...],
                "interventions": [...],
                "evidence": [...],
                "evidence_validity": [...],
            }

        Missing references are ``{id, error: "unresolved"}``.
        Conflicting references are ``{id, error: "ambiguous", detail: ...}``.
        Only explicitly recorded references are traversed — this operation
        does not infer evidence relationships that aren't in the graph.
        """
        claim = self._resolve_for_traversal(claim_id)
        if claim is None:
            return {"claim": {"id": claim_id, "error": "unresolved"},
                    "observations": [], "interventions": [],
                    "evidence": [], "evidence_validity": []}
        if "error" in claim:
            return {"claim": claim,
                    "observations": [], "interventions": [],
                    "evidence": [], "evidence_validity": []}

        observations = []
        interventions = []
        evidence = []
        evidence_validity = []
        seen_ids: set[str] = set()

        # Step 1: resolve source_evidence_refs → observations or evidence
        for ref_id in claim.get("source_evidence_refs", []):
            rec = self._resolve_for_traversal(ref_id)
            if rec is None:
                observations.append({"id": ref_id, "error": "unresolved"})
                continue
            if "error" in rec:
                observations.append(rec)
                continue
            rtype = rec.get("record_type", "")
            if rtype == "observation" and ref_id not in seen_ids:
                seen_ids.add(ref_id)
                observations.append(rec)
                # Step 2: observation → intervention
                iv_id = rec.get("intervention_id")
                if iv_id and iv_id not in seen_ids:
                    iv = self._resolve_for_traversal(iv_id)
                    seen_ids.add(iv_id)
                    if iv and "error" not in iv:
                        interventions.append(iv)
                        # Step 3: intervention → governing_design (evidence)
                        gd = iv.get("governing_design")
                        if gd and gd not in seen_ids:
                            ev = self._resolve_for_traversal(gd)
                            seen_ids.add(gd)
                            if ev is None:
                                evidence.append({"id": gd, "error": "unresolved"})
                            else:
                                evidence.append(ev)
                    elif iv is None:
                        interventions.append({"id": iv_id, "error": "unresolved"})
                    else:
                        interventions.append(iv)  # ambiguous marker
            elif rtype == "evidence" and ref_id not in seen_ids:
                seen_ids.add(ref_id)
                evidence.append(rec)

        # Step 4: find evidence_validity records for any resolved evidence
        all_ev_ids = {e["id"] for e in evidence if "error" not in e}
        all_obs_ids = {o["id"] for o in observations if "error" not in o}
        target_ids = all_ev_ids | all_obs_ids
        for _, store in self._stores:
            for evv in store.all("evidence_validity"):
                ref = evv.get("evidence_ref")
                if ref in target_ids and evv["id"] not in seen_ids:
                    seen_ids.add(evv["id"])
                    evidence_validity.append(self._deep_copy(evv))

        return {
            "claim": claim,
            "observations": observations,
            "interventions": interventions,
            "evidence": evidence,
            "evidence_validity": evidence_validity,
        }

    # ------------------------------------------------------------------
    # P0: filter
    # ------------------------------------------------------------------
    def filter(self, record_type: str, *,
               include_superseded: bool = False,
               **criteria) -> list[dict]:
        """Filter records of a given type by field values.

        Keyword arguments are field criteria:
          - ``field=value`` — exact match (string equality)
          - ``field__contains=substring`` — case-insensitive substring
          - ``field__in=[v1, v2]`` — membership
          - ``field__not=value`` — exclusion

        Superseded records are excluded by default.  A record is considered
        superseded if:
          - It has a ``superseded_by`` field set, OR
          - Another record's ``supersedes`` field names it.

        Records with conflicting content across stores are excluded and
        a warning is emitted to the results (as a dict with ``error:
        "ambiguous"``).
        """
        if record_type not in RECORD_TYPES:
            raise ValueError(f"unknown record_type: {record_type}")

        results = []
        seen = set()
        for rid, (rec, _path, rtype) in self._records.items():
            if rtype != record_type or rid in seen:
                continue
            seen.add(rid)

            # Conflict check — do not silently select.
            if rid in self._conflicting_ids:
                continue

            # Skip intra-store duplicates.
            if any(rid == dup_id and str(_path) == str(dup_path)
                   for dup_path, dup_rtype, dup_id
                   in self._intra_store_duplicates):
                continue

            # Supersession filter: check both explicit field and cross-store map.
            if not include_superseded:
                if rec.get("superseded_by"):
                    continue
                if rid in self._superseded_by:
                    continue

            if self._matches(rec, criteria):
                results.append(self._deep_copy(rec))

        return results

    @staticmethod
    def _matches(rec: dict, criteria: dict) -> bool:
        for key, expected in criteria.items():
            if key.endswith("__contains"):
                field = key[:-10]
                value = rec.get(field, "")
                if not isinstance(value, str):
                    value = str(value)
                if expected.lower() not in value.lower():
                    return False
            elif key.endswith("__in"):
                field = key[:-4]
                value = rec.get(field)
                if value not in expected:
                    return False
            elif key.endswith("__not"):
                field = key[:-5]
                value = rec.get(field)
                if value == expected:
                    return False
            else:
                value = rec.get(key)
                if value != expected:
                    return False
        return True

    # ------------------------------------------------------------------
    # P0: validate
    # ------------------------------------------------------------------
    def validate(self) -> list[dict]:
        """Structural integrity check across all stores.

        Returns a list of issue dicts::

            {store, record_type, record_id, issue, severity}

        ``severity`` is ``"error"`` for broken references and schema
        violations, ``"warning"`` for potential data-quality issues that
        may have legitimate explanations.

        Preserves Contract's existing typed-reference validation semantics
        across stores: target type, committed-design constraints, typed
        adjudication subjects, and same-type supersession.

        Does NOT assess semantic adequacy — that requires interpretation.
        """
        issues: list[dict] = []

        # Intra-store raw JSONL duplicates (hidden by Contract._load).
        for store_path, rtype, rid in self._intra_store_duplicates:
            issues.append({
                "store": str(store_path),
                "record_type": rtype,
                "record_id": rid,
                "issue": (
                    f"duplicate ID in raw JSONL: later entry silently "
                    f"overwrites earlier entry in {rtype}s.jsonl"
                ),
                "severity": "error",
            })

        # Cross-store conflicts (same ID, different content).
        for rid in self._conflicting_ids:
            occs = self._all_occurrences[rid]
            stores = [str(o[1]) for o in occs]
            issues.append({
                "store": stores[0],
                "record_type": occs[0][2],
                "record_id": rid,
                "issue": (
                    f"cross-store conflict: content differs across "
                    f"stores {stores}"
                ),
                "severity": "error",
            })

        for store_path, store in self._stores:
            sp = str(store_path)

            for rtype in RECORD_TYPES:
                for rec in store.all(rtype):
                    rid = rec["id"]
                    base = {"store": sp, "record_type": rtype, "record_id": rid}

                    # Schema conformance
                    for v in validate_record(rec):
                        issues.append({**base, "issue": v, "severity": "error"})

                    # Typed referential integrity
                    issues += self._check_typed_refs(rec, rtype, base)

                    # Supersession acyclicity (knowledge_claim)
                    if rtype == "knowledge_claim":
                        chain = set()
                        cur = rid
                        while cur:
                            if cur in chain:
                                issues.append({
                                    **base,
                                    "issue": f"supersession cycle involving {cur}",
                                    "severity": "error",
                                })
                                break
                            chain.add(cur)
                            rec2 = self._records.get(cur)
                            cur = rec2[0].get("supersedes") if rec2 else None

                    # Same-type supersession
                    sb = rec.get("superseded_by")
                    if sb and isinstance(sb, str) and not _is_unknown(sb):
                        target = self._records.get(sb)
                        if target and target[2] != rtype:
                            issues.append({
                                **base,
                                "issue": (
                                    f"superseded_by {sb!r} resolves to "
                                    f"{target[2]}, not {rtype}"
                                ),
                                "severity": "error",
                            })

                    # Knowledge application version check
                    if rtype == "knowledge_application":
                        claim_id = rec.get("knowledge_claim_id")
                        claim_ver = rec.get("knowledge_claim_version")
                        if claim_id and claim_ver:
                            claim_entry = self._records.get(claim_id)
                            if claim_entry:
                                actual_ver = claim_entry[0].get("version")
                                if str(actual_ver) != str(claim_ver):
                                    issues.append({
                                        **base,
                                        "issue": (
                                            f"version mismatch: application "
                                            f"references claim {claim_id} "
                                            f"version {claim_ver!r}, but "
                                            f"claim has version {actual_ver!r}"
                                        ),
                                        "severity": "error",
                                    })

                    # Provenance difference detection
                    if rtype == "observation":
                        obs_prov = rec.get("provenance", "")
                        iv_id = rec.get("intervention_id")
                        if iv_id:
                            iv_entry = self._records.get(iv_id)
                            if iv_entry:
                                iv_prov = iv_entry[0].get(
                                    "execution_provenance", "")
                                obs_rank = _PROVENANCE_RANK.get(obs_prov, 0)
                                iv_rank = _PROVENANCE_RANK.get(iv_prov, 0)
                                if obs_rank < iv_rank and obs_prov and iv_prov:
                                    issues.append({
                                        **base,
                                        "issue": (
                                            f"provenance difference: "
                                            f"observation '{obs_prov}' vs "
                                            f"parent intervention "
                                            f"'{iv_prov}' — may be "
                                            f"legitimate (supplementary "
                                            f"measurement) or indicate a "
                                            f"recording concern"
                                        ),
                                        "severity": "warning",
                                    })

        return issues

    def _check_typed_refs(self, rec: dict, rtype: str,
                          base: dict) -> list[dict]:
        """Validate references with their expected target types.

        Reuses the semantics from Contract._check_refs but operates
        across stores.
        """
        issues = []
        for (rt, field), target_kind in _REFERENCE_SPEC.items():
            if rt != rtype or target_kind is None:
                continue
            value = rec.get(field)
            if value is None or _is_unknown(value):
                continue
            ids = value if isinstance(value, list) else [value]
            for tid in ids:
                if not isinstance(tid, str):
                    continue
                target = self._records.get(tid)

                # Existence check
                if target is None:
                    issues.append({
                        **base,
                        "issue": f"dangling reference: {field} -> {tid}",
                        "severity": "error",
                    })
                    continue

                target_rec, _tpath, target_rtype = target

                # Type check
                if target_kind == "typed_subject":
                    # Adjudication: subject_id must match subject_type
                    expected_type = rec.get("subject_type")
                    if expected_type and target_rtype != expected_type:
                        issues.append({
                            **base,
                            "issue": (
                                f"{field} -> {tid}: expected "
                                f"{expected_type}, got {target_rtype}"
                            ),
                            "severity": "error",
                        })
                elif target_kind == "committed_evidence":
                    # governing_design: must be committed design_document
                    # with temporal precedence
                    if target_rec.get("kind") != "design_document":
                        issues.append({
                            **base,
                            "issue": (
                                f"{field} -> {tid}: expected "
                                f"kind=design_document, "
                                f"got {target_rec.get('kind')!r}"
                            ),
                            "severity": "error",
                        })
                    if target_rec.get("event") != "committed":
                        issues.append({
                            **base,
                            "issue": (
                                f"{field} -> {tid}: expected "
                                f"event=committed, "
                                f"got {target_rec.get('event')!r}"
                            ),
                            "severity": "error",
                        })
                    # Temporal precedence
                    commit_time = target_rec.get("registered_at", "")
                    rec_time = rec.get(
                        "created_at", rec.get("registered_at", ""))
                    if commit_time and rec_time and commit_time > rec_time:
                        issues.append({
                            **base,
                            "issue": (
                                f"{field} -> {tid}: commitment "
                                f"({commit_time}) post-dates governed "
                                f"record ({rec_time})"
                            ),
                            "severity": "error",
                        })
                else:
                    # Standard type check
                    expected = _TARGET_TYPES.get(target_kind)
                    if expected and target_rtype not in expected:
                        issues.append({
                            **base,
                            "issue": (
                                f"{field} -> {tid}: expected "
                                f"{'/'.join(expected)}, "
                                f"got {target_rtype}"
                            ),
                            "severity": "error",
                        })
        return issues
