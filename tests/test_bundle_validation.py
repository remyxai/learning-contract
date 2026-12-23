"""Bundle-level validation — exercises the portable fixture through the
Contract implementation, checking cross-record references and temporal
semantics, not just per-record structural validity."""
import json
from pathlib import Path

import pytest

from learning_contract.contract import Contract
from learning_contract.schema import validate_record

FIXTURE = Path(__file__).parent.parent / "schemas" / "v0.1" / "bundle_fixture.json"


@pytest.fixture
def bundle():
    return json.loads(FIXTURE.read_text())


@pytest.fixture
def loaded_store(tmp_path, bundle):
    """Load the bundle into a Contract store for cross-record validation."""
    store = Contract(tmp_path, create=True)
    for rtype, recs in bundle["records"].items():
        for rec in recs:
            store.add(rtype, **{k: v for k, v in rec.items() if k != "record_type"})
    return store


class TestBundleStructural:
    def test_all_records_pass_schema_validation(self, bundle):
        for rtype, recs in bundle["records"].items():
            for rec in recs:
                v = validate_record(rec)
                assert v == [], f"{rtype}/{rec['id']}: {v}"

    def test_all_nine_types_populated(self, bundle):
        for rtype in ("decision_point", "intervention", "observation",
                      "knowledge_claim", "knowledge_application", "outcome",
                      "adjudication", "evidence_validity", "evidence"):
            assert len(bundle["records"].get(rtype, [])) > 0, \
                f"{rtype} has no records in the fixture"

    def test_record_counts_match(self, bundle):
        for rtype, recs in bundle["records"].items():
            assert bundle["record_counts"][rtype] == len(recs)


class TestBundleCrossRecord:
    def test_referential_integrity(self, loaded_store):
        problems = loaded_store.validate()
        assert problems == [], problems

    def test_commitment_integrity(self, loaded_store):
        """Governed interventions reference a committed design."""
        problems = loaded_store.validate()
        assert not any("not committed" in p for p in problems), problems
        assert not any("post-dates" in p for p in problems), problems


class TestBundleTemporalReplay:
    def test_dp1_excludes_future_evidence(self, loaded_store):
        """dp1 at 00:03:00 should see obs1 (00:02:30) but NOT obs_dist (00:04:30)."""
        proj = loaded_store.decision_time_projection("dp1")
        evidence_ids = [e.get("id") for e in proj["evidence_at_decision_time"]
                        if not e.get("error")]
        assert "obs1" in evidence_ids
        assert "obs_dist" not in evidence_ids

    def test_dp1_preserves_prior_execution_results(self, loaded_store):
        """int1 executed at 00:02:00 (before dp1 at 00:03:00): results preserved."""
        proj = loaded_store.decision_time_projection("dp1")
        int1 = next(a for a in proj["eligible_actions"] if a.get("id") == "int1")
        assert int1["actual_result"] == {"coverage": 0.873}
        assert int1["execution_status"] == "executed"

    def test_dp1_strips_future_execution(self, loaded_store):
        """int2 executed at 00:04:00 (after dp1 at 00:03:00): results hidden."""
        proj = loaded_store.decision_time_projection("dp1")
        int2 = next(a for a in proj["eligible_actions"] if a.get("id") == "int2")
        assert int2["actual_result"] == {"status": "not_yet"}
        assert int2["execution_status"] == {"status": "not_yet"}

    def test_dp2_sees_all_evidence(self, loaded_store):
        """dp2 at 00:05:00 should see both obs1 and obs_dist."""
        proj = loaded_store.decision_time_projection("dp2")
        evidence_ids = [e.get("id") for e in proj["evidence_at_decision_time"]
                        if not e.get("error")]
        assert "obs1" in evidence_ids
        assert "obs_dist" in evidence_ids


class TestBundleSchemaConsistency:
    """The portable fixture must pass BOTH the published JSON schemas
    AND the reference implementation — exposing discrepancies between them."""

    def test_all_records_pass_jsonschema(self, bundle):
        import jsonschema
        for rtype, recs in bundle["records"].items():
            schema = json.loads((FIXTURE.parent / f"{rtype}.json").read_text())
            for rec in recs:
                jsonschema.validate(rec, schema)

    def test_all_records_pass_validate_record(self, bundle):
        for rtype, recs in bundle["records"].items():
            for rec in recs:
                v = validate_record(rec)
                assert v == [], f"{rtype}/{rec['id']}: {v}"

    def test_loaded_bundle_passes_contract_validate(self, loaded_store):
        problems = loaded_store.validate()
        assert problems == [], problems


class TestBundleKnowledgeLifecycle:
    def test_supersession_chain(self, loaded_store):
        """kc2 supersedes kc1; both exist."""
        kc1 = loaded_store.get("knowledge_claim", "kc1")
        kc2 = loaded_store.get("knowledge_claim", "kc2")
        assert kc1 is not None
        assert kc2 is not None
        assert kc2["supersedes"] == "kc1"

    def test_normative_claim_has_authority(self, loaded_store):
        """The normative claim carries category, authority_class, authority_ref."""
        kc_norm = loaded_store.get("knowledge_claim", "kc_norm")
        assert kc_norm["category"] == "normative"
        assert kc_norm["authority_class"] == "encoded_behavior"
        assert "test_time_series_regression.py" in kc_norm["authority_ref"]

    def test_knowledge_application_references_decision(self, loaded_store):
        """ka1 applies kc_norm to dp2 with applicability assessment."""
        problems = loaded_store.validate()
        assert not any("ka1" in p for p in problems), problems

    def test_evidence_scope_fields_present(self, loaded_store):
        """The revised claim carries both established_scope and claim_scope."""
        kc2 = loaded_store.get("knowledge_claim", "kc2")
        assert "21 seeds" in kc2["established_scope"]
        assert "mean coverage" in kc2["claim_scope"]
