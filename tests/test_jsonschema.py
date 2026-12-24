"""Independent JSON Schema validation — exercises the published schema
documents using a standards-compliant validator, not the Python
validate_record() function. An external implementation can determine
structural conformance from these schemas alone."""
import json
from pathlib import Path

import jsonschema
import pytest

SCHEMA_DIR = Path(__file__).parent.parent / "schemas" / "v0.1"


def _load_schema(name):
    return json.loads((SCHEMA_DIR / f"{name}.json").read_text())


def _validate(record, schema):
    jsonschema.validate(record, schema)


class TestJsonSchemaValidRecords:
    """Positive: valid records pass the published JSON schemas."""

    def test_observation(self):
        schema = _load_schema("observation")
        _validate({
            "record_type": "observation", "id": "obs1",
            "investigation_id": "inv1", "intervention_id": "int1",
            "measured_property": "coverage", "value": 0.87,
            "conditions": "seed 42", "instrument": "pytest",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }, schema)

    def test_evidence_with_committed_event(self):
        schema = _load_schema("evidence")
        _validate({
            "record_type": "evidence", "id": "ev1",
            "investigation_id": "inv1", "kind": "design_document",
            "ref": "sha256:abc", "description": "committed design",
            "registered_by": "agent", "registered_at": "2026-01-01T00:00:00Z",
            "event": "committed",
        }, schema)

    def test_knowledge_claim_with_category_and_authority(self):
        schema = _load_schema("knowledge_claim")
        _validate({
            "record_type": "knowledge_claim", "id": "kc1", "version": "1",
            "statement": "Coverage is 87.3%",
            "knowledge_type": "scoped_finding",
            "category": "empirical",
            "authority_class": "encoded_behavior",
            "established_scope": "single seed, 150 points",
            "claim_scope": "SPCI coverage at seed 42",
            "source_evidence_refs": ["obs1"],
            "derivation_method": "measured",
            "applicability_conditions": "head 9571aa9",
            "exclusion_conditions": "other seeds may differ",
            "adjudication_status": "unadjudicated",
        }, schema)

    def test_intervention_with_unknown_result(self):
        schema = _load_schema("intervention")
        _validate({
            "record_type": "intervention", "id": "int1",
            "investigation_id": "inv1",
            "name": "probe", "intended_purpose": "baseline",
            "fidelity": 0, "execution_status": "proposed",
            "actual_result": {"status": "not_yet"},
        }, schema)

    def test_decision_point_with_unknown_eligible_actions(self):
        schema = _load_schema("decision_point")
        _validate({
            "record_type": "decision_point", "id": "dp1",
            "investigation_id": "inv1", "sequence": 1,
            "objective": "apply prior knowledge",
            "evidence_known": ["ev1"],
            "uncertainty_summary": "applicability",
            "eligible_actions": {"status": "not_exposed"},
            "selected_action": {"status": "unknown"},
            "selection_rationale": "knowledge application",
            "selection_policy": "manual", "selection_policy_version": "1",
            "created_at": "2026-01-01T00:00:00Z",
        }, schema)


class TestJsonSchemaInvalidRecords:
    """Negative: invalid records are rejected by the published schemas."""

    def test_wrong_record_type(self):
        schema = _load_schema("observation")
        with pytest.raises(jsonschema.ValidationError):
            _validate({"record_type": "not_a_type", "id": "x"}, schema)

    def test_missing_required_field(self):
        schema = _load_schema("observation")
        with pytest.raises(jsonschema.ValidationError):
            _validate({"record_type": "observation", "id": "obs1"}, schema)

    def test_invalid_evidence_kind(self):
        schema = _load_schema("evidence")
        with pytest.raises(jsonschema.ValidationError):
            _validate({
                "record_type": "evidence", "id": "ev1",
                "investigation_id": "inv1", "kind": "made_up_kind",
                "ref": "sha", "description": "d",
                "registered_by": "a", "registered_at": "2026-01-01T00:00:00Z",
            }, schema)

    def test_invalid_category(self):
        schema = _load_schema("knowledge_claim")
        with pytest.raises(jsonschema.ValidationError):
            _validate({
                "record_type": "knowledge_claim", "id": "kc1", "version": "1",
                "statement": "x", "knowledge_type": "scoped_finding",
                "category": "invalid_category",
                "source_evidence_refs": ["obs1"],
                "derivation_method": "measured",
                "applicability_conditions": "c",
                "exclusion_conditions": "e",
                "adjudication_status": "unadjudicated",
            }, schema)

    def test_invalid_authority_class(self):
        schema = _load_schema("knowledge_claim")
        with pytest.raises(jsonschema.ValidationError):
            _validate({
                "record_type": "knowledge_claim", "id": "kc1", "version": "1",
                "statement": "x", "knowledge_type": "scoped_finding",
                "authority_class": "divine_right",
                "source_evidence_refs": ["obs1"],
                "derivation_method": "measured",
                "applicability_conditions": "c",
                "exclusion_conditions": "e",
                "adjudication_status": "unadjudicated",
            }, schema)

    def test_unknown_marker_in_disallowed_field(self):
        """An observation's id cannot be an unknown marker."""
        schema = _load_schema("observation")
        with pytest.raises(jsonschema.ValidationError):
            _validate({
                "record_type": "observation",
                "id": {"status": "unknown"},  # id must be a string
                "investigation_id": "inv1", "intervention_id": "int1",
                "measured_property": "x", "value": 1,
                "conditions": "c", "instrument": "i",
                "provenance": "directly_observed",
                "created_at": "2026-01-01T00:00:00Z",
            }, schema)
