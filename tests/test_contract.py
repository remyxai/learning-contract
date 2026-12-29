#!/usr/bin/env python3
"""Learning contract v2 — acceptance-criteria tests.

Exercises every design rule as executable checks:
  referential integrity, temporal integrity (replay excludes post-decision
  observations), outcome integrity (unexecuted never gets a result),
  replay determinism, unknown-marker discipline, schema validation.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from learning_contract.contract import Contract, ContractError  # noqa: E402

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
    tmp = Path(tempfile.mkdtemp(prefix="lc_v2_test_"))
    return Contract(tmp, create=True), tmp


def main() -> int:
    print("=== referential integrity ===")
    c, tmp = fresh_contract()
    try:
        c.add("decision_point",
              id="dp1", investigation_id="inv1", sequence=0,
              objective="test", evidence_known=["obs-NOPE"],
              uncertainty_summary="u", eligible_actions=["iv-NOPE"],
              selected_action={"status": "unknown"},
              selection_rationale="r", selection_policy="p",
              selection_policy_version="1", created_at="2026-12-20T00:00:00Z")
        problems = c.validate()
        check("dangling observation + intervention refs are caught",
              any("dangling" in p for p in problems))
    finally:
        shutil.rmtree(tmp)

    print("=== outcome integrity: unexecuted never gets a result ===")
    c, tmp = fresh_contract()
    try:
        # direct add attempts to give a non-executed intervention a result
        try:
            c.add("intervention",
                  id="iv1", investigation_id="inv1", name="n",
                  intended_purpose="p", fidelity=0,
                  execution_status="deferred", actual_result="it worked")
            check("deferred intervention with fabricated result REJECTED", False)
        except ContractError:
            check("deferred intervention with fabricated result REJECTED", True)
        # the typed adder enforces it silently
        rid = c.add_intervention(
            id="iv2", investigation_id="inv1", name="n",
            intended_purpose="p", fidelity=0, execution_status="proposed",
            actual_result="should become unknown")
        iv = c.get("intervention", rid)
        check("proposed intervention's actual_result forced to UNKNOWN",
              iv["actual_result"]["status"] == "unknown")
        # executed interventions keep real results
        rid = c.add_intervention(
            id="iv3", investigation_id="inv1", name="n",
            intended_purpose="p", fidelity=1, execution_status="executed",
            actual_result="measured: 3.2% improvement")
        check("executed intervention keeps its measured result",
              c.get("intervention", rid)["actual_result"] == "measured: 3.2% improvement")
    finally:
        shutil.rmtree(tmp)

    print("=== temporal integrity: replay excludes post-decision observations ===")
    c, tmp = fresh_contract()
    try:
        c.add("observation",
              id="obs1", investigation_id="inv1", intervention_id="iv0",
              measured_property="p", value="v", conditions="c",
              instrument="i", provenance="direct",
              created_at="2026-12-20T00:00:00Z")
        c.add("observation",
              id="obs2", investigation_id="inv1", intervention_id="iv0",
              measured_property="p", value="LATER", conditions="c",
              instrument="i", provenance="direct",
              created_at="2026-12-21T00:00:00Z")
        c.add("decision_point",
              id="dp1", investigation_id="inv1", sequence=0,
              objective="o", evidence_known=["obs1", "obs2"],
              uncertainty_summary="u", eligible_actions=["iv1"],
              selected_action="iv1", selection_rationale="r",
              selection_policy="p", selection_policy_version="1",
              created_at="2026-12-20T12:00:00Z")
        proj = c.decision_time_projection("dp1")
        check("pre-decision observation included",
              proj["evidence_at_decision_time"][0]["id"] == "obs1")
        check("post-decision observation EXCLUDED with violation note",
              proj["evidence_at_decision_time"][1].get("error", "").startswith(
                  "TEMPORAL VIOLATION"))
        # replay determinism
        proj2 = c.decision_time_projection("dp1")
        check("replay is deterministic", proj == proj2)
    finally:
        shutil.rmtree(tmp)

    print("=== unknown-marker discipline ===")
    c, tmp = fresh_contract()
    try:
        try:
            c.add("decision_point",
                  id="dp1", investigation_id="inv1", sequence=0,
                  objective="o", evidence_known=[],
                  uncertainty_summary="u", eligible_actions=[],
                  selected_action={"status": "made-up-status"},
                  selection_rationale="r", selection_policy="p",
                  selection_policy_version="1", created_at="2026-12-20T00:00:00Z")
            check("made-up unknown status REJECTED", False)
        except ContractError:
            check("made-up unknown status REJECTED", True)
        try:
            c.add("decision_point",
                  id="dp2", investigation_id="inv1", sequence=0,
                  objective="o", evidence_known=[],
                  uncertainty_summary={"status": "unknown"},  # not allowed: required populated
                  eligible_actions=[], selected_action="x",
                  selection_rationale="r", selection_policy="p",
                  selection_policy_version="1", created_at="2026-12-20T00:00:00Z")
            check("unknown-marker on a required-populated field REJECTED", False)
        except ContractError:
            check("unknown-marker on a required-populated field REJECTED", True)
    finally:
        shutil.rmtree(tmp)

    print("=== learning eligibility on an empty contract ===")
    c, tmp = fresh_contract()
    try:
        el = c.learning_eligibility()
        check("all three tasks unsupported on empty records",
              all(el[t]["verdict"] == "unsupported"
                  for t in ("T1_next_investigation", "T2_intervention_outcome",
                            "T3_finding_applicability")))
    finally:
        shutil.rmtree(tmp)

    print("=== knowledge provenance: claims must reference observations ===")
    c, tmp = fresh_contract()
    try:
        c.add("knowledge_claim",
              id="kc1", version=1,
              statement="matched information access is required for valid comparison",
              knowledge_type="general_principle",
              source_evidence_refs=["obs-DOES-NOT-EXIST"],
              derivation_method="m", applicability_conditions="a",
              exclusion_conditions="e", adjudication_status="unadjudicated")
        check("claim with dangling evidence ref is caught",
              any("dangling" in p for p in c.validate()))
    finally:
        shutil.rmtree(tmp)

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())


def test_unknown_marker_inside_ref_list_does_not_crash_or_dangle(tmp_path):
    """List-typed reference fields may legitimately carry an unknown
    marker entry (decision_point.evidence_known = [{"status":
    "no_evidence_registered"}] for decisions that preceded any committed
    design). Validation must skip the marker, not hash it (unhashable
    dict) and not report it dangling."""
    from learning_contract.contract import Contract
    c = Contract(tmp_path, create=True)
    c.add("decision_point",
          id="dp1", investigation_id="inv_x", objective="decide",
          evidence_known=[{"status": "no_evidence_registered"}],
          eligible_actions=[{"status": "not_yet"}], uncertainty_summary="u",
          selected_action={"status": "not_yet"},
          selection_rationale="none recorded",
          sequence="s1",
          selection_policy="unstructured",
          selection_policy_version="0",
          created_at="2026-12-29T00:00:00+00:00")
    problems = c.validate()
    assert problems == [], problems


def test_ref_list_marker_and_malformed_handling(tmp_path):
    """Positive AND negative cases for list-typed reference fields:
    well-formed unknown markers skip; malformed entries (int, dict
    without 'status') are REPORTED, never silently skipped; genuine
    dangling string refs still dangle."""
    from learning_contract.contract import Contract
    c = Contract(tmp_path, create=True)
    # well-formed marker: valid
    c.add("decision_point",
          id="dp_ok", investigation_id="inv_x", objective="o",
          evidence_known=[{"status": "no_evidence_registered"}],
          eligible_actions=[{"status": "not_yet"}], uncertainty_summary="u",
          selected_action={"status": "not_yet"},
          selection_rationale="r", sequence="s",
          selection_policy="p", selection_policy_version="0",
          created_at="2026-12-29T00:00:00+00:00")
    # malformed int entry + dict-without-status + genuine dangling ref
    c._append("decision_point", {
          "record_type": "decision_point",
          "id": "dp_bad", "investigation_id": "inv_x", "objective=": "o",
          "objective": "o",
          "evidence_known": [123, {"no_status": True}, "obs_nonexistent"],
          "eligible_actions": [{"status": "not_yet"}],
          "uncertainty_summary": "u",
          "selected_action": {"status": "not_yet"},
          "selection_rationale": "r", "sequence": "s",
          "selection_policy": "p", "selection_policy_version": "0",
          "created_at": "2026-12-29T00:00:00+00:00"})
    problems = c.validate()
    joined = " | ".join(problems)
    assert "dp_bad" in joined and "malformed" in joined, problems
    assert "non-string id" in joined and "without 'status'" in joined, problems
    assert "dangling evidence_known -> obs_nonexistent" in joined, problems
    assert not any("dp_ok" in p for p in problems), problems
