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
        # validate() must check the observation->intervention reference too,
        # not just decision_point->evidence. obs1 cites int1; int1 is present
        # by the time validate() runs, so the bundle is clean. (The dangling
        # direction is covered by TestReferenceIntegrity below.)
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="run test", intended_purpose="measure coverage",
                  fidelity=0, execution_status="executed",
                  actual_result={"coverage": 0.87},
                  actual_cost={"wall_seconds": 16},
                  execution_provenance="directly_observed",
                  created_at=_ts(2))
        store.add("observation", id="obs1", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="coverage", value=0.87,
                  conditions="seed 42", instrument="pytest",
                  provenance="directly_observed",
                  created_at=_ts(1), discriminates="coverage deficit")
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

    def test_missing_timestamp_detected(self, store):
        # a governed intervention with no created_at cannot be checked for
        # commitment precedence — that absence must itself be flagged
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
                  governing_design="design1")
        problems = store.validate()
        assert any("no created_at" in p for p in problems), problems


class TestTemporalReplay:
    def test_post_decision_results_stripped(self, store):
        # int1 is created at _ts(5), after the decision at _ts(2): every
        # post-decision field — actual_result, actual_cost AND
        # execution_status — must read {"status": "not_yet"} in the
        # decision-time projection.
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

    def test_already_executed_results_preserved(self, store):
        """An intervention that COMPLETED BEFORE the decision should have
        its results preserved — they were genuinely known."""
        store.add("intervention", id="int_prior", investigation_id="inv1",
                  name="prior experiment", intended_purpose="baseline",
                  fidelity=0, execution_status="executed",
                  actual_result={"coverage": 0.87},
                  actual_cost={"wall_seconds": 16},
                  execution_provenance="directly_observed",
                  created_at=_ts(1))
        store.add("observation", id="obs_prior", investigation_id="inv1",
                  intervention_id="int_prior",
                  measured_property="coverage", value=0.87,
                  conditions="seed 42", instrument="pytest",
                  provenance="directly_observed",
                  created_at=_ts(1), discriminates="")
        store.add("decision_point", id="dp_after", investigation_id="inv1",
                  sequence=1, objective="decide based on prior results",
                  evidence_known=["obs_prior"],
                  uncertainty_summary="is the deficit a defect?",
                  eligible_actions=["int_prior"],
                  selected_action={"status": "unknown"},
                  selection_rationale="assessing",
                  selection_policy="manual", selection_policy_version="1",
                  created_at=_ts(3))
        proj = store.decision_time_projection("dp_after")
        for action in proj["eligible_actions"]:
            if action.get("id") == "int_prior":
                # results PRESERVED — the intervention completed before the decision
                assert action["actual_result"] == {"coverage": 0.87}
                assert action["actual_cost"] == {"wall_seconds": 16}
                assert action["execution_status"] == "executed"

    def test_proposed_before_completed_after_stripped(self, store):
        """An intervention PROPOSED before a decision but COMPLETED afterward
        must NOT expose its results during replay."""
        store.add("intervention", id="int_delayed", investigation_id="inv1",
                  name="delayed experiment", intended_purpose="verify",
                  fidelity=1, execution_status="executed",
                  actual_result={"improvement": 0.3},
                  actual_cost={"wall_seconds": 600},
                  execution_provenance="directly_observed",
                  created_at=_ts(1),
                  outcome_available_at=_ts(10))  # completed AFTER dp
        store.add("decision_point", id="dp_mid", investigation_id="inv1",
                  sequence=1, objective="decide before delayed results",
                  evidence_known=["int_delayed"],
                  uncertainty_summary="waiting for results",
                  eligible_actions=["int_delayed"],
                  selected_action={"status": "unknown"},
                  selection_rationale="results not yet available",
                  selection_policy="manual", selection_policy_version="1",
                  created_at=_ts(5))
        proj = store.decision_time_projection("dp_mid")
        for action in proj["eligible_actions"]:
            if action.get("id") == "int_delayed":
                # proposed at _ts(1) BUT outcome at _ts(10) — after dp at _ts(5)
                assert action["actual_result"] == {"status": "not_yet"}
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
        # The intervention both measurements came from (observations must
        # reference an intervention that exists — see TestReferenceIntegrity).
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="run SPCI", intended_purpose="measure coverage",
                  fidelity=0, execution_status="executed",
                  actual_result={"coverage": 0.873},
                  execution_provenance="directly_observed",
                  created_at=_ts(0))
        # The single-seed measurement that backed kc1.
        store.add("observation", id="obs_spci", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="SPCI coverage", value=0.873,
                  conditions="seed 42, n=150", instrument="pytest",
                  provenance="directly_observed",
                  established_scope="single seed, 150 points",
                  created_at=_ts(0))
        # The 21-seed distribution measurement. kc2 must cite THIS record
        # (alongside obs_spci) — a revision claiming "mean across 21 seeds"
        # while still citing only the single-seed observation is precisely
        # the evidence-fidelity failure the established_scope/claim_scope
        # pair exists to expose: the claim's scope grew without the
        # supporting evidence growing with it.
        store.add("observation", id="obs_distribution", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="SPCI coverage", value=0.854,
                  conditions="21 seeds, n=150 each", instrument="pytest",
                  provenance="directly_observed",
                  established_scope="21 seeds, 150 points each",
                  created_at=_ts(1))
        store.add("knowledge_claim", id="kc1", investigation_id="inv1",
                  statement="SPCI coverage is 87.3%",
                  knowledge_type="scoped_finding",
                  source_evidence_refs=["obs_spci"],
                  derivation_method="measured",
                  applicability_conditions="seed 42, n=150; "
                                           "estimator config at head 9571aa9",
                  exclusion_conditions="other seeds may differ",
                  established_scope="single seed, 150 points",
                  claim_scope="SPCI coverage at seed 42",
                  adjudication_status="pending",
                  created_at=_ts(2),
                  version="1")
        store.add("knowledge_claim", id="kc2", investigation_id="inv1",
                  statement="SPCI mean coverage is 85.4% across 21 seeds",
                  knowledge_type="scoped_finding",
                  source_evidence_refs=["obs_spci", "obs_distribution"],
                  derivation_method="measured",
                  applicability_conditions="21 seeds, n=150 each; "
                                           "estimator config at head 9571aa9",
                  exclusion_conditions="other configs untested",
                  established_scope="21 seeds, 150 points each",
                  claim_scope="SPCI mean coverage across series draws",
                  adjudication_status="pending",
                  created_at=_ts(3),
                  version="2", supersedes="kc1")
        # both versions exist
        assert store.get("knowledge_claim", "kc1") is not None
        assert store.get("knowledge_claim", "kc2") is not None
        # scope fields distinguish what each version's evidence establishes
        # from what each version asserts
        assert store.get("knowledge_claim", "kc1")["established_scope"] == \
            "single seed, 150 points"
        assert store.get("knowledge_claim", "kc1")["claim_scope"] == \
            "SPCI coverage at seed 42"
        assert store.get("knowledge_claim", "kc2")["established_scope"] == \
            "21 seeds, 150 points each"
        assert store.get("knowledge_claim", "kc2")["claim_scope"] == \
            "SPCI mean coverage across series draws"
        # kc2's evidence base actually contains the distribution measurement
        assert "obs_distribution" in store.get("knowledge_claim", "kc2")[
            "source_evidence_refs"]
        assert store.validate() == []

    def test_evidence_registration_distinct_from_availability(self, store):
        store.add("evidence", id="ev1", investigation_id="inv1",
                  kind="external_tool_output", ref="sha256:deadbeef",
                  description="CI log (unavailable after export)",
                  registered_by="agent", registered_at=_ts(1))
        # the registration exists even though no payload is embedded
        assert store.get("evidence", "ev1") is not None
        assert store.validate() == []


class TestEvidentialAdequacy:
    def test_overscoped_claim_flagged(self, store):
        """Negative evidentiary-adequacy fixture.

        The claim's claim_scope (all series draws) is broader than its
        established_scope (one seed). The contract validates this
        STRUCTURALLY — it is a well-formed record, and the schema cannot
        judge scope adequacy in general — but the scope pair makes the
        overreach machine-readable: adjudication_status="disputed" marks
        it, and any consumer comparing the two fields can flag it without
        parsing prose.
        """
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="run SPCI", intended_purpose="measure coverage",
                  fidelity=0, execution_status="executed",
                  actual_result={"coverage": 0.873},
                  execution_provenance="directly_observed",
                  created_at=_ts(0))
        store.add("observation", id="obs_spci", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="SPCI coverage", value=0.873,
                  conditions="seed 42, n=150", instrument="pytest",
                  provenance="directly_observed",
                  established_scope="single seed, 150 points",
                  created_at=_ts(1))
        store.add("knowledge_claim", id="kc_overscoped",
                  investigation_id="inv1",
                  statement="SPCI coverage is reliable across all draws",
                  knowledge_type="scoped_finding",
                  source_evidence_refs=["obs_spci"],
                  derivation_method="measured",
                  applicability_conditions="n=150; "
                                           "estimator config at head 9571aa9",
                  exclusion_conditions="none recorded",
                  # the overreach: claims every draw, evidence covers one seed
                  established_scope="single seed, 150 points",
                  claim_scope="SPCI coverage across all series draws",
                  adjudication_status="disputed",
                  created_at=_ts(2),
                  version="1")
        # structurally valid: validate() reports no violations
        assert store.validate() == []
        rec = store.get("knowledge_claim", "kc_overscoped")
        assert rec["established_scope"] == "single seed, 150 points"
        assert rec["claim_scope"] == "SPCI coverage across all series draws"
        assert rec["adjudication_status"] == "disputed"


class TestReferenceIntegrity:
    def test_observation_must_reference_intervention(self, store):
        store.add("observation", id="obs_dangling", investigation_id="inv1",
                  intervention_id="int_missing",
                  measured_property="x", value=1, conditions="c",
                  instrument="i", provenance="directly_observed",
                  created_at=_ts(1), discriminates="")
        problems = store.validate()
        assert any("dangling" in p and "int_missing" in p
                   for p in problems), problems

    def test_adjudication_subject_resolves(self, store):
        store.add("observation", id="obs1", investigation_id="inv1",
                  intervention_id="int1",
                  measured_property="x", value=1, conditions="c",
                  instrument="i", provenance="directly_observed",
                  created_at=_ts(1), discriminates="")
        store.add("intervention", id="int1", investigation_id="inv1",
                  name="probe", intended_purpose="baseline",
                  fidelity=0, execution_status="executed",
                  actual_result={"ok": True},
                  execution_provenance="directly_observed",
                  created_at=_ts(2))
        store.add("adjudication", id="adj1",
                  subject_type="knowledge_claim",
                  subject_id="kc_missing",
                  criteria="evidence supports statement",
                  reviewer="human:reviewer", independence="human_review",
                  verdict="accepted",
                  supporting_evidence_refs=["obs1"],
                  created_at=_ts(3))
        problems = store.validate()
        assert any("dangling" in p and "kc_missing" in p
                   for p in problems), problems


class TestClaimVersionValidation:
    def test_matching_version_validates(self, store):
        store.add("knowledge_claim", id="kc1", version="1",
                  statement="x", knowledge_type="scoped_finding",
                  source_evidence_refs=["obs_placeholder"], derivation_method="measured",
                  applicability_conditions="c", exclusion_conditions="e",
                  adjudication_status="unadjudicated")
        store.add("observation", id="obs_placeholder", investigation_id="inv1",
                  intervention_id="int_placeholder", measured_property="x",
                  value=1, conditions="c", instrument="i",
                  provenance="directly_observed", created_at=_ts(0))
        store.add("intervention", id="int_placeholder", investigation_id="inv1",
                  name="placeholder", intended_purpose="ref target",
                  fidelity=0, execution_status="executed",
                  actual_result={"ok": True})
        store.add("decision_point", id="dp1", investigation_id="inv1",
                  sequence=1, objective="o", evidence_known=["obs_placeholder"],
                  uncertainty_summary="u", eligible_actions=["int_placeholder"],
                  selected_action={"status": "unknown"},
                  selection_rationale="r",
                  selection_policy="p", selection_policy_version="1",
                  created_at=_ts(1))
        store.add("knowledge_application", id="ka1",
                  knowledge_claim_id="kc1", knowledge_claim_version="1",
                  target_decision_id="dp1",
                  applicability_assessment="applicable",
                  applicability_rationale="conditions hold",
                  action_influenced="applied",
                  revalidation_required="on change")
        assert store.validate() == []

    def test_mismatched_version_flagged(self, store):
        store.add("knowledge_claim", id="kc1", version="2",
                  statement="revised", knowledge_type="scoped_finding",
                  source_evidence_refs=["obs_placeholder"], derivation_method="measured",
                  applicability_conditions="c", exclusion_conditions="e",
                  adjudication_status="unadjudicated")
        store.add("observation", id="obs_placeholder", investigation_id="inv1",
                  intervention_id="int_placeholder", measured_property="x",
                  value=1, conditions="c", instrument="i",
                  provenance="directly_observed", created_at=_ts(0))
        store.add("intervention", id="int_placeholder", investigation_id="inv1",
                  name="placeholder", intended_purpose="ref target",
                  fidelity=0, execution_status="executed",
                  actual_result={"ok": True})
        store.add("decision_point", id="dp1", investigation_id="inv1",
                  sequence=1, objective="o", evidence_known=["obs_placeholder"],
                  uncertainty_summary="u", eligible_actions=["int_placeholder"],
                  selected_action={"status": "unknown"},
                  selection_rationale="r",
                  selection_policy="p", selection_policy_version="1",
                  created_at=_ts(1))
        store.add("knowledge_application", id="ka1",
                  knowledge_claim_id="kc1", knowledge_claim_version="1",
                  target_decision_id="dp1",
                  applicability_assessment="applicable",
                  applicability_rationale="conditions hold",
                  action_influenced="applied",
                  revalidation_required="on change")
        problems = store.validate()
        assert any("version" in p and "does not match" in p for p in problems)


class TestEligibleActionsUnknown:
    """eligible_actions may be an unknown marker when alternatives were
    not formally proposed (e.g. knowledge-application decisions)."""

    def test_unknown_eligible_actions_validates(self, store):
        store.add("evidence", id="ev_design", investigation_id="inv1",
                  kind="design_document", ref="sha256:abc",
                  description="design", registered_by="agent",
                  registered_at=_ts(1), event="committed")
        store.add("decision_point", id="dp_apply", investigation_id="inv1",
                  sequence=1, objective="apply prior knowledge",
                  evidence_known=["ev_design"],
                  uncertainty_summary="applicability assessment",
                  eligible_actions={"status": "not_exposed"},
                  selected_action={"status": "unknown"},
                  selection_rationale="knowledge application, no intervention proposed",
                  selection_policy="knowledge_application",
                  selection_policy_version="1",
                  created_at=_ts(2))
        assert store.validate() == []

    def test_unknown_eligible_actions_in_replay(self, store):
        store.add("evidence", id="ev_design", investigation_id="inv1",
                  kind="design_document", ref="sha256:abc",
                  description="design", registered_by="agent",
                  registered_at=_ts(1), event="committed")
        store.add("decision_point", id="dp_apply", investigation_id="inv1",
                  sequence=1, objective="apply prior knowledge",
                  evidence_known=["ev_design"],
                  uncertainty_summary="applicability assessment",
                  eligible_actions={"status": "not_exposed"},
                  selected_action={"status": "unknown"},
                  selection_rationale="knowledge application",
                  selection_policy="knowledge_application",
                  selection_policy_version="1",
                  created_at=_ts(1))
        proj = store.decision_time_projection("dp_apply")
        # The unknown marker should be preserved in the replay
        assert len(proj["eligible_actions"]) == 1
        assert proj["eligible_actions"][0] == {"status": "not_exposed"}


class TestManifest:
    def test_manifest_counts_all_nine_types(self, store):
        m = store.manifest()
        assert m["format"] == "learning-contract/v0.1-alpha"
        assert len(m["record_counts"]) == 9
        assert "evidence" in m["record_counts"]
