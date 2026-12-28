"""ID-format diagnostics (LC-1) — non-normative implementation checks.

Origin: a real campaign store carried an id containing whitespace. The id is
valid per the JSON Schemas (`"id": {"type": "string", "minLength": 1}`) and
per the specification (records cross-reference by id, no grammar
constraint), so it passed every normative check — and still fragmented
tooling that splits or trims identifiers.

Design decision (reviewed): implementation-specific DIAGNOSTIC, not a
normative conformance change. `validate()` keeps accepting schema-valid
ids; `diagnostics()` surfaces the fragility without blocking.
"""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from learning_contract.contract import Contract

OBS_ID = "obs_ok"
CLAIM_ID_WHITESPACE = "kc has space"

INTERVENTION = {
    "record_type": "intervention",
    "id": "iv1",
    "investigation_id": "inv_ext_1",
    "name": "n",
    "intended_purpose": "p",
    "actual_result": "r",
    "fidelity": 1,
    "execution_status": "executed",
    "created_at": "2026-12-28T00:00:00Z",
}
OBSERVATION = {
    "record_type": "observation",
    "id": OBS_ID,
    "investigation_id": "inv_ext_1",
    "intervention_id": "iv1",
    "measured_property": "m",
    "value": "v",
    "conditions": "c",
    "instrument": "i",
    "provenance": "directly_observed",
    "created_at": "2026-12-28T00:00:00Z",
}
CLAIM = {
    "record_type": "knowledge_claim",
    "id": CLAIM_ID_WHITESPACE,
    "version": "1",
    "statement": "s",
    "knowledge_type": "scoped_finding",
    "claim_scope": "s",
    "established_scope": "es",
    "exclusion_conditions": "ex",
    "applicability_conditions": "ap",
    "source_evidence_refs": [OBS_ID],
    "derivation_method": "investigation",
    "adjudication_status": "unadjudicated",
    "created_at": "2026-12-28T00:00:00Z",
}


@pytest.fixture
def store(tmp_path: Path) -> Path:
    """Persist fixtures in canonical per-record-type files, exactly as a
    conformant store would (the whitespace-id claim lives in
    knowledge_claims.jsonl, NOT observations.jsonl)."""
    d = tmp_path / "store"
    d.mkdir()
    (d / "interventions.jsonl").write_text(json.dumps(INTERVENTION) + "\n")
    (d / "observations.jsonl").write_text(json.dumps(OBSERVATION) + "\n")
    (d / "knowledge_claims.jsonl").write_text(json.dumps(CLAIM) + "\n")
    return d


def test_whitespace_id_flagged_as_non_normative_diagnostic(store):
    c = Contract(store)
    diags = c.diagnostics()
    assert any(CLAIM_ID_WHITESPACE in d for d in diags)
    assert any("non-normative" in d for d in diags)


def test_whitespace_id_does_not_fail_normative_validation(store):
    c = Contract(store)
    assert c.validate() == [], (
        "a schema-valid whitespace id must produce zero normative problems")


def test_clean_store_produces_no_diagnostics_and_no_problems(tmp_path):
    d = tmp_path / "clean"
    d.mkdir()
    (d / "interventions.jsonl").write_text(json.dumps(INTERVENTION) + "\n")
    (d / "observations.jsonl").write_text(json.dumps(OBSERVATION) + "\n")
    (d / "knowledge_claims.jsonl").write_text(
        json.dumps({**CLAIM, "id": "kc_clean_id"}) + "\n")
    c = Contract(d)
    assert c.diagnostics() == []
    assert c.validate() == []


def test_padded_id_flagged(tmp_path):
    d = tmp_path / "padded"
    d.mkdir()
    (d / "interventions.jsonl").write_text(json.dumps(INTERVENTION) + "\n")
    (d / "observations.jsonl").write_text(json.dumps(OBSERVATION) + "\n")
    (d / "knowledge_claims.jsonl").write_text(
        json.dumps({**CLAIM, "id": "  kc_padded  "}) + "\n")
    assert len(Contract(d).diagnostics()) == 1


def test_ids_are_never_normalized(store):
    c = Contract(store)
    stored = c.get("knowledge_claim", CLAIM_ID_WHITESPACE)
    assert stored is not None and stored["id"] == CLAIM_ID_WHITESPACE
    # the raw file is untouched
    assert CLAIM_ID_WHITESPACE in (store / "knowledge_claims.jsonl").read_text()


def test_references_resolve_verbatim_through_whitespace_id(store):
    """The claim's evidence chain must resolve end-to-end despite the
    fragile id — diagnostics flag the risk, they do not break resolution."""
    c = Contract(store)
    assert c.get("knowledge_claim", CLAIM_ID_WHITESPACE) is not None
    assert c.get("observation", OBS_ID) is not None
    problems = [p for p in c.validate() if "dangling" in p]
    assert problems == []


def test_non_string_ids_do_not_crash_diagnostics(store):
    with (store / "observations.jsonl").open("a") as fh:
        fh.write(json.dumps({**OBSERVATION, "id": 123}) + "\n")
    assert isinstance(Contract(store).diagnostics(), list)


def test_whitespace_id_is_valid_per_json_schema():
    """Compatibility anchor: the problematic id is conformant per the
    normative JSON Schemas — which is exactly why this is a diagnostic,
    not a validation error."""
    schema = json.loads(
        (Path(__file__).parent.parent / "schemas" / "v0.1" / "knowledge_claim.json")
        .read_text()
    )
    jsonschema.validate(CLAIM, schema)
