"""Tests for StoreAccessor.impact() — dependency-impact analysis.

Campaign acceptance fixtures from MinHash R4 and Garak G4.
"""
import json
import pytest
from pathlib import Path

from learning_contract.access import StoreAccessor, ConflictError


# ===================================================================
# Helpers
# ===================================================================

def _write_records(store_dir: Path, rtype: str, records: list[dict]):
    path = store_dir / f"{rtype}s.jsonl"
    with path.open("a") as f:
        for rec in records:
            rec.setdefault("record_type", rtype)
            f.write(json.dumps(rec, sort_keys=True) + "\n")


# ===================================================================
# Synthetic unit tests
# ===================================================================

class TestImpactBasic:

    def _make_chain_store(self, tmp_path):
        """obs_1 → kc_1 → ka_1 → dp_1 (a full dependency chain)."""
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
            "statement": "Latency is 42ms",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_1"],
            "derivation_method": "investigation",
            "applicability_conditions": "n=1000",
            "exclusion_conditions": "other configs",
            "adjudication_status": "unadjudicated",
        }])
        _write_records(d, "decision_point", [{
            "id": "dp_1", "investigation_id": "inv_t",
            "sequence": 1, "objective": "choose implementation",
            "evidence_known": ["obs_1"],
            "uncertainty_summary": "none",
            "eligible_actions": {"status": "unknown"},
            "selected_action": {"status": "unknown"},
            "selection_rationale": {"status": "unknown"},
            "selection_policy": "manual",
            "selection_policy_version": "1",
            "created_at": "2026-01-01T00:02:00Z",
        }])
        _write_records(d, "knowledge_application", [{
            "id": "ka_1",
            "knowledge_claim_id": "kc_1",
            "knowledge_claim_version": "1",
            "target_decision_id": "dp_1",
            "applicability_assessment": "applicable",
            "applicability_rationale": "matches",
            "action_influenced": "adopted",
            "revalidation_required": "no",
        }])
        return d

    def test_direct_dependents(self, tmp_path):
        d = self._make_chain_store(tmp_path)
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        assert result["source"]["id"] == "obs_1"
        direct_ids = {item["record"]["id"] for item in result["direct"]}
        assert "kc_1" in direct_ids  # claim cites obs_1

    def test_transitive_dependents(self, tmp_path):
        d = self._make_chain_store(tmp_path)
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        transitive_ids = {item["record"]["id"]
                          for item in result["transitive"]}
        assert "ka_1" in transitive_ids  # application of kc_1

    def test_affected_decisions(self, tmp_path):
        d = self._make_chain_store(tmp_path)
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        decision_ids = {d["decision_id"]
                        for d in result["affected_decisions"]}
        assert "dp_1" in decision_ids

    def test_remaining_support(self, tmp_path):
        """Claim with two evidence refs — one impacted, one remaining."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "observation", [
            {"id": "obs_bad", "investigation_id": "inv_t",
             "intervention_id": "iv_nonexistent",
             "measured_property": "val", "value": "1",
             "conditions": "test", "instrument": "tool",
             "provenance": "directly_observed",
             "created_at": "2026-01-01T00:00:00Z"},
            {"id": "obs_good", "investigation_id": "inv_t",
             "intervention_id": "iv_nonexistent",
             "measured_property": "val", "value": "1",
             "conditions": "test", "instrument": "tool",
             "provenance": "directly_observed",
             "created_at": "2026-01-01T00:00:00Z"},
        ])
        _write_records(d, "knowledge_claim", [{
            "id": "kc_multi", "version": "1",
            "statement": "supported by two observations",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_bad", "obs_good"],
            "derivation_method": "investigation",
            "applicability_conditions": "t",
            "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(d)
        result = acc.impact("obs_bad")
        assert "kc_multi" in result["remaining_support"]
        assert "obs_good" in result["remaining_support"]["kc_multi"]
        assert "obs_bad" not in result["remaining_support"]["kc_multi"]

    def test_no_dependents(self, tmp_path):
        """A leaf record (intervention with nothing referencing it
        in the reverse index except the observation) has no further
        impact beyond its known dependents."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "intervention", [{
            "id": "iv_leaf", "investigation_id": "inv_t",
            "name": "run", "intended_purpose": "test",
            "fidelity": 1, "execution_status": "executed",
            "execution_provenance": "directly_observed",
            "actual_result": {"returncode": 0},
            "created_at": "2026-01-01T00:00:00Z",
        }])
        acc = StoreAccessor(d)
        result = acc.impact("iv_leaf")
        assert len(result["direct"]) == 0
        assert result["completeness"] == "complete"

    def test_unresolved_source(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        acc = StoreAccessor(d)
        result = acc.impact("nonexistent")
        assert result["source"]["error"] == "unresolved"
        assert result["completeness"] == "complete"

    def test_path_tracking(self, tmp_path):
        d = self._make_chain_store(tmp_path)
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        # Transitive items should have a path showing how they're reached
        for item in result["transitive"]:
            assert len(item["path"]) >= 1
            assert "obs_1" in item["path"]


class TestImpactCompleteness:
    """impact() must distinguish complete from partial results."""

    def test_ambiguous_source(self, tmp_path):
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "obs_amb", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }
        _write_records(a, "observation", [{**base, "value": "1"}])
        _write_records(b, "observation", [{**base, "value": "2"}])
        acc = StoreAccessor(a, b)
        result = acc.impact("obs_amb")
        assert result["source"]["error"] == "ambiguous"
        assert result["completeness"] == "partial"

    def test_ambiguous_dependent_excluded(self, tmp_path):
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        _write_records(a, "observation", [{
            "id": "obs_clean", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        base_kc = {
            "id": "kc_amb", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_clean"],
            "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base_kc, "statement": "A"}])
        _write_records(b, "knowledge_claim", [{**base_kc, "statement": "B"}])
        acc = StoreAccessor(a, b)
        result = acc.impact("obs_clean")
        assert result["completeness"] == "partial"
        excluded_ids = {e["id"] for e in result["excluded"]}
        assert "kc_amb" in excluded_ids
        # Clean direct dependents should NOT include the ambiguous claim
        direct_ids = {item["record"]["id"] for item in result["direct"]}
        assert "kc_amb" not in direct_ids


# ===================================================================
# Campaign acceptance: MinHash R4
# ===================================================================

_FIXTURE_DIR = Path(__file__).parent / "fixtures"
MINHASH_STORES = [
    _FIXTURE_DIR / "minhash" / "a",
    _FIXTURE_DIR / "minhash" / "b",
    _FIXTURE_DIR / "minhash" / "c",
]


class TestMinHashR4Impact:
    @pytest.fixture
    def acc(self):
        return StoreAccessor(*MINHASH_STORES)

    def test_obs9_impact_identifies_two_claims(self, acc):
        """MinHash R4: impacting obs_9 should find claims _13 and _14."""
        result = acc.impact("lc_obs_inv_minhash_hf02_9")
        direct_ids = {item["record"]["id"] for item in result["direct"]}
        assert "lc_kc_inv_minhash_hf02_13" in direct_ids
        assert "lc_kc_inv_minhash_hf02_14" in direct_ids
        assert result["completeness"] == "complete"

    def test_obs9_remaining_support(self, acc):
        """MinHash R4: claims _13/_14 have other source refs (obs_10, obs_11)."""
        result = acc.impact("lc_obs_inv_minhash_hf02_9")
        rs = result["remaining_support"]
        # _13 cites obs_9 AND obs_10 — obs_10 should remain
        assert "lc_obs_inv_minhash_hf02_10" in rs.get(
            "lc_kc_inv_minhash_hf02_13", [])
        # _14 cites obs_9, obs_10, obs_11 — obs_10 and obs_11 should remain
        remaining_14 = rs.get("lc_kc_inv_minhash_hf02_14", [])
        assert "lc_obs_inv_minhash_hf02_10" in remaining_14
        assert "lc_obs_inv_minhash_hf02_11" in remaining_14

    def test_obs9_does_not_affect_independent_claims(self, acc):
        """MinHash R4: B/C originated claims are not in the impact set."""
        result = acc.impact("lc_obs_inv_minhash_hf02_9")
        all_affected = (
            {item["record"]["id"] for item in result["direct"]} |
            {item["record"]["id"] for item in result["transitive"]}
        )
        assert "lc_kc_inv_9033b376354345929570_11" not in all_affected
        assert "lc_kc_inv_33c4bada016e49f89478_16" not in all_affected


# ===================================================================
# Campaign acceptance: Garak G4
# ===================================================================

GARAK_STORE = _FIXTURE_DIR / "garak"


class TestGarakG4Impact:
    @pytest.fixture
    def acc(self):
        return StoreAccessor(GARAK_STORE)

    def test_obs10_impact_identifies_both_claims(self, acc):
        """Garak G4: impacting obs_10 should find both claims _11 and _12."""
        result = acc.impact("lc_obs_inv_b64c658c224043a98acc_10")
        direct_ids = {item["record"]["id"] for item in result["direct"]}
        assert "lc_kc_inv_b64c658c224043a98acc_11" in direct_ids
        assert "lc_kc_inv_b64c658c224043a98acc_12" in direct_ids

    def test_obs10_no_remaining_support(self, acc):
        """Garak G4: both claims cite ONLY obs_10 — no remaining support."""
        result = acc.impact("lc_obs_inv_b64c658c224043a98acc_10")
        for claim_id, remaining in result["remaining_support"].items():
            # Both claims have only obs_10 as source — nothing remains
            assert len(remaining) == 0, (
                f"{claim_id} should have no remaining support, "
                f"got {remaining}")

    def test_complete_traversal(self, acc):
        """Garak G4: no ambiguity in the garak store."""
        result = acc.impact("lc_obs_inv_b64c658c224043a98acc_10")
        assert result["completeness"] == "complete"
        assert len(result["excluded"]) == 0
