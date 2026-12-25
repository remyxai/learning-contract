"""Tests for the MCP server adapter — dispatch logic only.

These tests exercise _dispatch() directly without requiring an MCP
transport layer, so they run in CI without the mcp package.
"""
import json
import pytest
from pathlib import Path

from learning_contract.access import StoreAccessor, ConflictError
from learning_contract.mcp_server import _dispatch


def _write_records(store_dir: Path, rtype: str, records: list[dict]):
    path = store_dir / f"{rtype}s.jsonl"
    with path.open("a") as f:
        for rec in records:
            rec.setdefault("record_type", rtype)
            f.write(json.dumps(rec, sort_keys=True) + "\n")


def _make_store(tmp_path):
    d = tmp_path / "store"
    d.mkdir()
    _write_records(d, "intervention", [{
        "id": "iv_1", "investigation_id": "inv_t",
        "name": "run", "intended_purpose": "test",
        "fidelity": 1, "execution_status": "executed",
        "execution_provenance": "directly_observed",
        "actual_result": {"returncode": 0},
        "created_at": "2026-01-01T00:00:00Z",
    }])
    _write_records(d, "observation", [{
        "id": "obs_1", "investigation_id": "inv_t",
        "intervention_id": "iv_1",
        "measured_property": "latency_ms", "value": "42",
        "conditions": "n=1000", "instrument": "bench",
        "provenance": "directly_observed",
        "created_at": "2026-01-01T00:01:00Z",
    }])
    _write_records(d, "knowledge_claim", [{
        "id": "kc_1", "version": "1",
        "statement": "Latency is 42ms under test conditions",
        "knowledge_type": "scoped_finding",
        "source_evidence_refs": ["obs_1"],
        "derivation_method": "investigation",
        "applicability_conditions": "n=1000",
        "exclusion_conditions": "other configs",
        "adjudication_status": "unadjudicated",
    }])
    return d


class TestDispatch:

    @pytest.fixture
    def acc(self, tmp_path):
        d = _make_store(tmp_path)
        return StoreAccessor(d)

    def test_resolve_found(self, acc):
        result = _dispatch(acc, "lc_resolve", {"record_id": "obs_1"})
        assert result["found"] is True
        assert result["record"]["id"] == "obs_1"

    def test_resolve_not_found(self, acc):
        result = _dispatch(acc, "lc_resolve",
                           {"record_id": "nonexistent"})
        assert result["found"] is False

    def test_resolve_with_type(self, acc):
        result = _dispatch(acc, "lc_resolve",
                           {"record_id": "obs_1",
                            "record_type": "observation"})
        assert result["found"] is True
        result = _dispatch(acc, "lc_resolve",
                           {"record_id": "obs_1",
                            "record_type": "knowledge_claim"})
        assert result["found"] is False

    def test_dependents(self, acc):
        result = _dispatch(acc, "lc_dependents",
                           {"record_id": "obs_1"})
        dep_ids = {d["record_id"] for d in result["dependents"]}
        assert "kc_1" in dep_ids

    def test_support(self, acc):
        result = _dispatch(acc, "lc_support",
                           {"claim_id": "kc_1"})
        assert result["claim"]["id"] == "kc_1"
        obs_ids = [o["id"] for o in result["observations"]
                   if "error" not in o]
        assert "obs_1" in obs_ids

    def test_filter(self, acc):
        result = _dispatch(acc, "lc_filter",
                           {"record_type": "knowledge_claim"})
        assert len(result["records"]) == 1

    def test_filter_with_criteria(self, acc):
        result = _dispatch(acc, "lc_filter", {
            "record_type": "knowledge_claim",
            "criteria": {"statement__contains": "42ms"},
        })
        assert len(result["records"]) == 1
        result = _dispatch(acc, "lc_filter", {
            "record_type": "knowledge_claim",
            "criteria": {"statement__contains": "nonexistent"},
        })
        assert len(result["records"]) == 0

    def test_validate(self, acc):
        result = _dispatch(acc, "lc_validate", {})
        assert "errors" in result
        assert "warnings" in result
        assert isinstance(result["total_issues"], int)

    def test_impact(self, acc):
        result = _dispatch(acc, "lc_impact",
                           {"record_id": "obs_1"})
        assert result["source"]["id"] == "obs_1"
        direct_ids = {item["record"]["id"]
                      for item in result["direct"]}
        assert "kc_1" in direct_ids

    def test_unknown_tool(self, acc):
        with pytest.raises(ValueError, match="unknown tool"):
            _dispatch(acc, "nonexistent_tool", {})


class TestServerSafeguards:

    def test_bounded_json_valid(self):
        """Oversized responses return valid JSON, not truncated."""
        from learning_contract.mcp_server import _bounded_json
        big = {"data": "x" * 1000}
        result = _bounded_json(big, max_size=50)
        # Must parse as valid JSON.
        parsed = json.loads(result)
        assert parsed["error"] == "response_too_large"
        assert parsed["max_size"] == 50

    def test_bounded_json_passthrough(self):
        from learning_contract.mcp_server import _bounded_json
        small = {"ok": True}
        result = _bounded_json(small, max_size=10000)
        assert json.loads(result)["ok"] is True

    def test_invalid_max_response_size(self):
        from learning_contract.mcp_server import create_server, MIN_RESPONSE_SIZE
        with pytest.raises(ValueError, match=str(MIN_RESPONSE_SIZE)):
            create_server([Path("/tmp")], max_response_size=0)
        with pytest.raises(ValueError, match=str(MIN_RESPONSE_SIZE)):
            create_server([Path("/tmp")], max_response_size=-1)
        with pytest.raises(ValueError, match=str(MIN_RESPONSE_SIZE)):
            create_server([Path("/tmp")], max_response_size=100)

    def test_symlink_escape_in_store_file(self, tmp_path):
        """Symlinked JSONL file escaping the store root is rejected."""
        from learning_contract.mcp_server import _validate_store_roots
        store = tmp_path / "store"
        store.mkdir()
        # Write a legit file
        (store / "knowledge_claims.jsonl").write_text("")
        # Create a symlink escaping the store
        outside = tmp_path / "outside.jsonl"
        outside.write_text('{"id": "escaped"}')
        link = store / "observations.jsonl"
        link.symlink_to(outside)
        with pytest.raises(ValueError, match="symlink escape"):
            _validate_store_roots([store])


# Campaign acceptance: MCP dispatch against real fixtures

_FIXTURE_DIR = Path(__file__).parent / "fixtures"
MINHASH_STORES = [
    _FIXTURE_DIR / "minhash" / "a",
    _FIXTURE_DIR / "minhash" / "b",
    _FIXTURE_DIR / "minhash" / "c",
]
GARAK_STORE = _FIXTURE_DIR / "garak"


class TestMCPCampaignFixtures:

    def test_minhash_dependents_via_mcp(self):
        acc = StoreAccessor(*MINHASH_STORES)
        result = _dispatch(acc, "lc_dependents",
                           {"record_id": "lc_obs_inv_minhash_hf02_9"})
        claim_ids = {d["record_id"] for d in result["dependents"]
                     if d["field"] == "source_evidence_refs"}
        assert "lc_kc_inv_minhash_hf02_13" in claim_ids
        assert "lc_kc_inv_minhash_hf02_14" in claim_ids

    def test_garak_filter_supersession_via_mcp(self):
        acc = StoreAccessor(GARAK_STORE)
        result = _dispatch(acc, "lc_filter", {
            "record_type": "knowledge_claim",
            "criteria": {"statement__contains": "bit-identical"},
        })
        assert len(result["records"]) == 1
        assert result["records"][0]["version"] == "2"

    def test_garak_impact_via_mcp(self):
        acc = StoreAccessor(GARAK_STORE)
        result = _dispatch(acc, "lc_impact",
                           {"record_id": "lc_obs_inv_b64c658c224043a98acc_10"})
        direct_ids = {item["record"]["id"]
                      for item in result["direct"]}
        assert "lc_kc_inv_b64c658c224043a98acc_12" in direct_ids
