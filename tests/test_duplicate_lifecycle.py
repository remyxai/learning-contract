#!/usr/bin/env python3
"""Duplicate-capture interoperability — the portable duplicate lifecycle.

The producer (investigate reconcile/export) marks re-captured claims with
duplicate_of; this package owns the consumer side of the contract:
  - duplicate_of is an explicit same-type reference (dangles are
    validation problems, not silent passes);
  - active()/active_claims() project the live knowledge view — two
    historically duplicated claims yield exactly ONE active finding;
  - the duplicate stays historically inspectable via all()/get();
  - distinct provenance is NEVER folded: different source refs are
    different claims, both active — duplicate_of marks deterministic
    re-capture only, never independent corroboration.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from learning_contract.contract import Contract  # noqa: E402

PASS = 0
FAIL = 0


def check(name, condition):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}")


def fresh_contract():
    tmp = Path(tempfile.mkdtemp(prefix="lc_dupinterop_"))
    return Contract(tmp, create=True), tmp


def add_obs(c, oid):
    if c.get("intervention", "iv-t") is None:
        c.add("intervention", id="iv-t", investigation_id="inv-t", name="t",
              intended_purpose="t", fidelity="high",
              execution_status="not_executed",
              actual_result={"status": "not_yet"})
    return c.add("observation", id=oid, investigation_id="inv-t",
                intervention_id="iv-t", measured_property="p", value=1,
                conditions="t", instrument="t", provenance="directly_observed",
                created_at="2027-01-01T00:00:00Z")


def add_claim(c, cid, **over):
    fields = {
        "statement": "A verified interpretation is not a verified brief.",
        "knowledge_type": "scoped_finding",
        "source_evidence_refs": ["obs-1"],
        "derivation_method": "manual review",
        "applicability_conditions": "brief verification",
        "exclusion_conditions": "none",
        "adjudication_status": "unadjudicated",
    }
    fields.update(over)
    return c.add("knowledge_claim", id=cid, version=1, **fields)


def _base_main() -> int:
    print("=== duplicate_of reference integrity ===")
    c, tmp = fresh_contract()
    try:
        add_obs(c, "obs-1")
        canonical = add_claim(c, "kc-canonical")
        add_claim(c, "kc-dup", duplicate_of=canonical)
        problems = c.validate()
        check("valid duplicate_of produces no validation problems", problems == [])

        c2 = Contract(tmp)
        add_obs(c2, "obs-2")
        add_claim(c2, "kc-dangle", duplicate_of="lc_kc_missing",
                  source_evidence_refs=["obs-2"])
        dangling = [p for p in c2.validate() if "duplicate_of" in p]
        check("dangling duplicate_of is reported",
              any("lc_kc_missing" in p for p in dangling))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("=== active projection: one active finding per capture identity ===")
    c, tmp = fresh_contract()
    try:
        canonical = add_claim(c, "kc-a")
        dup = add_claim(c, "kc-dup", duplicate_of=canonical)
        superseded = add_claim(c, "kc-sup", superseded_by=canonical)
        independent = add_claim(c, "kc-indep", statement="A distinct finding entirely.")

        active_ids = {rec["id"] for rec in c.active_claims()}
        check("exactly the canonical + independent claims are active",
              active_ids == {canonical, independent})
        check("duplicate retired from active but inspectable",
              dup not in active_ids and c.get("knowledge_claim", dup) is not None)
        check("superseded retired from active but inspectable",
              superseded not in active_ids
              and c.get("knowledge_claim", superseded) is not None)
        check("all() still exposes every record (audit trail)",
              len(c.all("knowledge_claim")) == 4)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("=== distinct provenance never folds ===")
    c, tmp = fresh_contract()
    try:
        # Same statement, DIFFERENT source refs: distinct provenance is a
        # distinct claim — both stay active. duplicate_of is reserved for
        # deterministic re-capture of the SAME capture identity.
        a = add_claim(c, "kc-prov1", source_evidence_refs=["obs-1"])
        b = add_claim(c, "kc-prov2", source_evidence_refs=["obs-2"])
        active = {rec["id"] for rec in c.active_claims()}
        check("distinct provenance yields two active findings", active == {a, b})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("=== is_active is pure record policy ===")
    check("record without edges is active", Contract.is_active({"id": "x"}))
    check("record with duplicate_of is retired",
          not Contract.is_active({"id": "x", "duplicate_of": "y"}))
    check("record with superseded_by is retired",
          not Contract.is_active({"id": "x", "superseded_by": "y"}))
    check("unknown-marker edge still retires (it IS a duplicate marker)",
          not Contract.is_active({"id": "x", "duplicate_of": {"status": "unknown"}}))

    return 1 if FAIL else 0


def _check(problems, needle):
    return any(needle in p for p in problems)


def _review_hardening():
    """Review hardening: self-links, cycles, incompatible duplicate
    identity, and duplicate retirement after canonical supersession."""
    global PASS, FAIL
    print("=== review hardening: self-links, cycles, identity, retirement ===")
    c, tmp = fresh_contract()
    try:
        add_obs(c, "obs-1")
        canonical = add_claim(c, "kc-canonical")
        add_claim(c, "kc-self", duplicate_of="kc-self")
        _check_self = _check(c.validate(), "self-referencing")
        print(f"  {'PASS' if _check_self else 'FAIL'} self-referencing duplicate_of reported")
        if not _check_self:
            FAIL += 1
        else:
            PASS += 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # cycle: A -> B -> A
    c, tmp = fresh_contract()
    try:
        add_obs(c, "obs-1")
        add_claim(c, "kc-a", duplicate_of="kc-b")
        add_claim(c, "kc-b", duplicate_of="kc-a")
        _check_cycle = _check(c.validate(), "cycle")
        print(f"  {'PASS' if _check_cycle else 'FAIL'} duplicate_of cycle reported")
        if _check_cycle:
            PASS += 1
        else:
            FAIL += 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # materially different capture identity
    c, tmp = fresh_contract()
    try:
        add_obs(c, "obs-1")
        add_claim(c, "kc-canonical")
        add_claim(c, "kc-diff", duplicate_of="kc-canonical",
                  statement="A COMPLETELY different finding.")
        _check_ident = _check(c.validate(), "materially different")
        print(f"  {'PASS' if _check_ident else 'FAIL'} duplicate against materially different claim reported")
        if _check_ident:
            PASS += 1
        else:
            FAIL += 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # canonical subsequently superseded: duplicate stays retired. The real
    # protocol shape (what investigate's exporter emits): the FORWARD
    # supersedes edge on the successor AND the superseded_by back-edge on
    # the predecessor.
    c, tmp = fresh_contract()
    try:
        add_obs(c, "obs-1")
        canonical = add_claim(c, "kc-canonical", superseded_by="kc-v2")
        dup = add_claim(c, "kc-dup", duplicate_of=canonical)
        c.add("knowledge_claim", id="kc-v2", version=1,
              statement="A verified interpretation is not a verified brief.",
              knowledge_type="scoped_finding",
              source_evidence_refs=["obs-1"], derivation_method="manual review",
              applicability_conditions="brief verification",
              exclusion_conditions="none", adjudication_status="unadjudicated",
              supersedes=canonical)
        active = {rec["id"] for rec in c.active_claims()}
        _retired_ok = (active == {"kc-v2"}
                       and c.get("knowledge_claim", dup) is not None
                       and c.get("knowledge_claim", canonical) is not None)
        print(f"  {'PASS' if _retired_ok else 'FAIL'} duplicate stays retired after canonical supersession")
        if _retired_ok:
            PASS += 1
        else:
            FAIL += 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _review_round2():
    """Second review round: duplicate identity must cover the documented
    capture identity (evidence, applicability, exclusions), and
    StoreAccessor.filter must project the same active view as
    Contract.active_claims."""
    global PASS, FAIL
    print("=== review round 2: full capture identity ===")
    # Same statement, DIFFERENT evidence: must NOT be markable as a duplicate.
    c, tmp = fresh_contract()
    try:
        add_obs(c, "obs-1")
        add_obs(c, "obs-2")
        add_claim(c, "kc-e1", source_evidence_refs=["obs-1"])
        add_claim(c, "kc-e2", source_evidence_refs=["obs-2"],
                  duplicate_of="kc-e1")
        _r2a = _check(c.validate(), "source_evidence_refs")
        print(f"  {'PASS' if _r2a else 'FAIL'} same wording, different evidence: duplicate rejected")
        PASS, FAIL = (PASS + 1, FAIL) if _r2a else (PASS, FAIL + 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Same statement, different applicability / exclusions.
    for field, value in (("applicability_conditions", "other regime"),
                         ("exclusion_conditions", "not none")):
        c, tmp = fresh_contract()
        try:
            add_obs(c, "obs-1")
            add_claim(c, "kc-a")
            add_claim(c, "kc-b", duplicate_of="kc-a", **{field: value})
            _r2b = _check(c.validate(), field)
            print(f"  {'PASS' if _r2b else 'FAIL'} same wording, different {field}: duplicate rejected")
            PASS, FAIL = (PASS + 1, FAIL) if _r2b else (PASS, FAIL + 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    print("=== review round 2: StoreAccessor active projection ===")
    from learning_contract.access import StoreAccessor
    c, tmp = fresh_contract()
    try:
        add_obs(c, "obs-1")
        canonical = add_claim(c, "kc-c")
        dup = add_claim(c, "kc-d", duplicate_of=canonical)
        sup = add_claim(c, "kc-s", superseded_by=canonical)

        acc = StoreAccessor(tmp)
        default_active = {r["id"] for r in acc.filter("knowledge_claim")}
        package_active = {r["id"] for r in c.active_claims()}
        _r2c = default_active == package_active == {canonical}
        print(f"  {'PASS' if _r2c else 'FAIL'} StoreAccessor.filter default == active_claims ({default_active})")
        PASS, FAIL = (PASS + 1, FAIL) if _r2c else (PASS, FAIL + 1)

        historical = {r["id"] for r in
                      acc.filter("knowledge_claim", include_superseded=True)}
        _r2d = historical == {canonical, dup, sup}
        print(f"  {'PASS' if _r2d else 'FAIL'} include_superseded=True keeps the audit trail ({len(historical)} records)")
        PASS, FAIL = (PASS + 1, FAIL) if _r2d else (PASS, FAIL + 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _review_round3():
    """Third review round: producer-consumer identity parity. The LC
    validator must agree with the producer's claim_capture_identity —
    scope/category are identity fields, and reordered source references
    are the SAME capture."""
    global PASS, FAIL
    print("=== review round 3: producer identity parity ===")
    # Scope/category differences are different captures.
    for field, value in (("established_scope", "distinct"),
                         ("claim_scope", "distinct"),
                         ("category", "methodological")):
        c, tmp = fresh_contract()
        try:
            add_obs(c, "obs-1")
            add_claim(c, "kc-p")
            add_claim(c, "kc-q", duplicate_of="kc-p", **{field: value})
            _ok = _check(c.validate(), field)
            print(f"  {'PASS' if _ok else 'FAIL'} different {field}: duplicate rejected")
            PASS, FAIL = (PASS + 1, FAIL) if _ok else (PASS, FAIL + 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # Reordered source references are the SAME capture.
    c, tmp = fresh_contract()
    try:
        add_obs(c, "obs-1")
        add_obs(c, "obs-2")
        add_claim(c, "kc-r1", source_evidence_refs=["obs-1", "obs-2"])
        add_claim(c, "kc-r2", duplicate_of="kc-r1",
                  source_evidence_refs=["obs-2", "obs-1"])
        probs = [p_ for p_ in c.validate() if "duplicate_of" in p_]
        _ok = not probs
        print(f"  {'PASS' if _ok else 'FAIL'} reordered source refs: valid duplicate"
              + (f" (problems: {probs})" if probs else ""))
        PASS, FAIL = (PASS + 1, FAIL) if _ok else (PASS, FAIL + 1)
        _active = len(c.active_claims()) == 1
        print(f"  {'PASS' if _active else 'FAIL'} reordered refs fold to one active claim")
        PASS, FAIL = (PASS + 1, FAIL) if _active else (PASS, FAIL + 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    _base_main()
    _review_hardening()
    _review_round2()
    _review_round3()
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())


def test_duplicate_lifecycle():
    """Pytest entry so CI runs the same checks as the standalone script."""
    assert main() == 0
