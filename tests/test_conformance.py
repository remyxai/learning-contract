"""Bundle-level conformance tests exercising the Contract implementation.

These go beyond per-record validation to test the semantic invariants
the specification requires: referential integrity, temporal integrity,
commitment integrity, replay fidelity, and the knowledge lifecycle.
"""
import json
import tempfile
from pathlib import Path

import pytest

from learning_contract.contract import Contract, ContractError
from learning_contract.schema import validate_record


@pytest.fixture
def store(tmp_path):
    return Contract(tmp_path, create=True)


def _ts(n):
    """Deterministic ISO timestamps for ordering."""
    return f"2026-01-01T00:{n:02d}:00Z"


class TestReferentialIntegrity:
    def test_valid_bundle_validates_clean(self, store):
        store.add("observation", id="obs1", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="coverage", value=0.87,
                  conditions="seed 42", instrument="pytest",
                  provenance="directly_observed",
                  created_at=_ts(1), discriminates="coverage deficit")
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="run test", intended_purpose="measure coverage",
                  fidelity=0, execution_status="executed",
                  actual_result={"coverage": 0.87},
                  actual_cost={"wall_seconds": 16},
                  execution_provenance="directly_observed",
                  created_at=_ts(2))
        store.add("decision_point", id="dp1", investigation_id="inv1",
                  sequence=1, objective="assess coverage",
                  evidence_known=["obs1"], uncertainty_summary="unknown",
                  eligible_actions=["int1"],
                  selected_action={"status": "unknown"},
                  selection_rationale="initial",
                  selection_policy="manual", selection_policy_version="1",
                  created_at=_ts(3))
        assert store.validate() == []

    def test_dangling_evidence_ref_caught(self, store):
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="probe", intended_purpose="baseline",
                  fidelity=0, execution_status="executed",
                  actual_result={"ok": True})
        store.add("decision_point", id="dp1", investigation_id="inv1",
                  sequence=1, objective="test",
                  evidence_known=["obs_missing"],
                  uncertainty_summary="u",
                  eligible_actions=["int1"],
                  selected_action={"status": "unknown"},
                  selection_rationale="r",
                  selection_policy="p", selection_policy_version="1",
                  created_at=_ts(1))
        problems = store.validate()
        assert any("dangling" in p and "obs_missing" in p for p in problems)


class TestCommitmentIntegrity:
    def test_governing_design_must_be_committed(self, store):
        # a draft (not committed) design document
        store.add("evidence", id="design1", investigation_id="inv1",
                  kind="design_document", ref="sha256:abc",
                  description="draft design",
                  registered_by="agent", registered_at=_ts(1))
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="experiment", intended_purpose="test",
                  fidelity=0, execution_status="executed",
                  actual_result={"ok": True},
                  actual_cost={"minutes": 5},
                  execution_provenance="directly_observed",
                  governing_design="design1",
                  created_at=_ts(2))
        problems = store.validate()
        assert any("not committed" in p for p in problems)

    def test_committed_design_validates_clean(self, store):
        store.add("evidence", id="design1", investigation_id="inv1",
                  kind="design_document", ref="sha256:abc",
                  description="committed design", event="committed",
                  registered_by="agent", registered_at=_ts(1))
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="experiment", intended_purpose="test",
                  fidelity=0, execution_status="executed",
                  actual_result={"ok": True},
                  actual_cost={"minutes": 5},
                  execution_provenance="directly_observed",
                  governing_design="design1",
                  created_at=_ts(2))
        problems = store.validate()
        assert problems == [], problems

    def test_late_commitment_detected(self, store):
        # commitment AFTER the governed intervention
        store.add("evidence", id="design1", investigation_id="inv1",
                  kind="design_document", ref="sha256:abc",
                  description="late commit", event="committed",
                  registered_by="agent", registered_at=_ts(5))
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="experiment", intended_purpose="test",
                  fidelity=0, execution_status="executed",
                  actual_result={"ok": True},
                  actual_cost={"minutes": 5},
                  execution_provenance="directly_observed",
                  governing_design="design1",
                  created_at=_ts(2))
        problems = store.validate()
        assert any("post-dates" in p for p in problems)


class TestTemporalReplay:
    def test_post_decision_results_stripped(self, store):
        store.add("observation", id="obs1", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="baseline", value=0.5,
                  conditions="initial", instrument="manual",
                  provenance="directly_observed",
                  created_at=_ts(1), discriminates="")
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="candidate", intended_purpose="compare",
                  fidelity=1, execution_status="executed",
                  actual_result={"improvement": 0.3},
                  actual_cost={"wall_seconds": 120},
                  execution_provenance="directly_observed",
                  created_at=_ts(5))
        store.add("decision_point", id="dp1", investigation_id="inv1",
                  sequence=1, objective="select treatment",
                  evidence_known=["obs1"],
                  uncertainty_summary="unknown effect",
                  eligible_actions=["int1"],
                  selected_action="int1",
                  selection_rationale="only candidate",
                  selection_policy="manual", selection_policy_version="1",
                  created_at=_ts(2))
        proj = store.decision_time_projection("dp1")
        for action in proj["eligible_actions"]:
            if action.get("id") == "int1":
                # actual_result and actual_cost must be stripped
                assert action["actual_result"] == {"status": "not_yet"}
                assert action["actual_cost"] == {"status": "not_yet"}
                assert action["execution_status"] == {"status": "not_yet"}

    def test_future_evidence_excluded(self, store):
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="probe", intended_purpose="baseline",
                  fidelity=0, execution_status="executed",
                  actual_result={"ok": True})
        store.add("observation", id="obs_early", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="x", value=1, conditions="c",
                  instrument="i", provenance="directly_observed",
                  created_at=_ts(1), discriminates="")
        store.add("observation", id="obs_late", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="y", value=2, conditions="c",
                  instrument="i", provenance="directly_observed",
                  created_at=_ts(5), discriminates="")
        store.add("decision_point", id="dp1", investigation_id="inv1",
                  sequence=1, objective="decide",
                  evidence_known=["obs_early", "obs_late"],
                  uncertainty_summary="u", eligible_actions=["int1"],
                  selected_action={"status": "unknown"},
                  selection_rationale="r",
                  selection_policy="p", selection_policy_version="1",
                  created_at=_ts(3))
        proj = store.decision_time_projection("dp1")
        ids = [e.get("id") for e in proj["evidence_at_decision_time"]]
        assert "obs_early" in ids
        assert any(e.get("error", "").startswith("TEMPORAL") for e in proj["evidence_at_decision_time"]
                   if e.get("id") == "obs_late")


class TestKnowledgeLifecycle:
    def test_supersession_preserves_history(self, store):
        store.add("observation", id="obs_spci", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="SPCI coverage", value=0.873,
                  conditions="seed 42, n=150", instrument="pytest",
                  provenance="directly_observed",
                  created_at=_ts(0))
        store.add("knowledge_claim", id="kc1", investigation_id="inv1",
                  statement="SPCI coverage is 87.3%",
                  knowledge_type="scoped_finding",
                  source_evidence_refs=["obs_spci"],
                  derivation_method="measured",
                  applicability_conditions="seed 42, n=150; "
                                           "estimator config at head 9571aa9",
                  exclusion_conditions="other seeds may differ",
                  adjudication_status="pending",
                  created_at=_ts(1),
                  version="1")
        store.add("knowledge_claim", id="kc2", investigation_id="inv1",
                  statement="SPCI mean coverage is 85.4% across 21 seeds",
                  knowledge_type="scoped_finding",
                  source_evidence_refs=["obs_spci"],
                  derivation_method="measured",
                  applicability_conditions="21 seeds, n=150 each; "
                                           "estimator config at head 9571aa9",
                  exclusion_conditions="other configs untested",
                  adjudication_status="pending",
                  created_at=_ts(2),
                  version="2", supersedes="kc1")
        # both versions exist
        assert store.get("knowledge_claim", "kc1") is not None
        assert store.get("knowledge_claim", "kc2") is not None
        assert store.validate() == []

    def test_evidence_registration_distinct_from_availability(self, store):
        store.add("evidence", id="ev1", investigation_id="inv1",
                  kind="external_tool_output", ref="sha256:deadbeef",
                  description="CI log (unavailable after export)",
                  registered_by="agent", registered_at=_ts(1))
        # the registration exists even though no payload is embedded
        assert store.get("evidence", "ev1") is not None
        assert store.validate() == []


class TestManifest:
    def test_manifest_counts_all_nine_types(self, store):
        m = store.manifest()
        assert m["format"] == "learning-contract/v0.1-alpha"
        assert len(m["record_counts"]) == 9
        assert "evidence" in m["record_counts"]
