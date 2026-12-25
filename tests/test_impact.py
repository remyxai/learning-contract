"""Tests for StoreAccessor.impact() — dependency-impact analysis.

Campaign acceptance fixtures from MinHash R4 and Garak G4.
"""
import json
import pytest
from pathlib import Path

from learning_contract.access import StoreAccessor, ConflictError


def _write_records(store_dir: Path, rtype: str, records: list[dict]):
    path = store_dir / f"{rtype}s.jsonl"
    with path.open("a") as f:
        for rec in records:
            rec.setdefault("record_type", rtype)
            f.write(json.dumps(rec, sort_keys=True) + "\n")


# ===================================================================
# Synthetic: full dependency chain
# ===================================================================

def _make_chain_store(tmp_path):
    """iv_1 → obs_1 → kc_1 → ka_1 → dp_1."""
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


class TestImpactBasic:

    def test_direct_dependents(self, tmp_path):
        d = _make_chain_store(tmp_path)
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        direct_ids = {item["record"]["id"] for item in result["direct"]}
        assert "kc_1" in direct_ids
        assert "dp_1" in direct_ids  # via evidence_known

    def test_transitive_dependents(self, tmp_path):
        d = _make_chain_store(tmp_path)
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        transitive_ids = {item["record"]["id"]
                          for item in result["transitive"]}
        assert "ka_1" in transitive_ids

    def test_affected_decisions_via_application(self, tmp_path):
        d = _make_chain_store(tmp_path)
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        decision_ids = {d["decision_id"]
                        for d in result["affected_decisions"]}
        assert "dp_1" in decision_ids

    def test_affected_decisions_via_evidence_known(self, tmp_path):
        """Decision points reached through evidence_known are included."""
        d = _make_chain_store(tmp_path)
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        decision_ids = {d["decision_id"]
                        for d in result["affected_decisions"]}
        assert "dp_1" in decision_ids

    def test_remaining_support_classification(self, tmp_path):
        """Remaining support distinguishes within/outside/unresolvable."""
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
             "measured_property": "val", "value": "2",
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
        rs = result["remaining_support"]["kc_multi"]
        assert "obs_bad" in rs["within_affected"]
        assert "obs_good" in rs["outside_affected"]
        assert len(rs["unresolvable"]) == 0

    def test_transitive_claims_get_remaining_support(self, tmp_path):
        """Remaining support calculated for transitive claims too."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "intervention", [{
            "id": "iv_bad", "investigation_id": "inv_t",
            "name": "run", "intended_purpose": "test",
            "fidelity": 1, "execution_status": "executed",
            "execution_provenance": "directly_observed",
            "actual_result": {"returncode": 0},
            "created_at": "2026-01-01T00:00:00Z",
        }])
        _write_records(d, "observation", [
            {"id": "obs_a", "investigation_id": "inv_t",
             "intervention_id": "iv_bad",
             "measured_property": "val", "value": "1",
             "conditions": "t", "instrument": "tool",
             "provenance": "directly_observed",
             "created_at": "2026-01-01T00:01:00Z"},
            {"id": "obs_b", "investigation_id": "inv_t",
             "intervention_id": "iv_bad",
             "measured_property": "val", "value": "2",
             "conditions": "t", "instrument": "tool",
             "provenance": "directly_observed",
             "created_at": "2026-01-01T00:01:00Z"},
            {"id": "obs_independent", "investigation_id": "inv_t",
             "intervention_id": "iv_other",
             "measured_property": "val", "value": "3",
             "conditions": "t", "instrument": "tool",
             "provenance": "directly_observed",
             "created_at": "2026-01-01T00:01:00Z"},
        ])
        # Claim citing both obs_a and obs_independent
        _write_records(d, "knowledge_claim", [{
            "id": "kc_trans", "version": "1",
            "statement": "supported by obs_a and obs_independent",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_a", "obs_independent"],
            "derivation_method": "investigation",
            "applicability_conditions": "t",
            "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(d)
        # Impact iv_bad → obs_a is direct, kc_trans is transitive
        result = acc.impact("iv_bad")
        assert "kc_trans" in result["remaining_support"]
        rs = result["remaining_support"]["kc_trans"]
        assert "obs_a" in rs["within_affected"]
        assert "obs_independent" in rs["outside_affected"]

    def test_no_dependents(self, tmp_path):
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

    def test_path_tracking(self, tmp_path):
        d = _make_chain_store(tmp_path)
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        for item in result["transitive"]:
            assert len(item["path"]) >= 1
            assert "obs_1" in item["path"]

    def test_cycle_guard(self, tmp_path):
        """Actual cycle: obs → kc_a supersedes kc_b supersedes kc_a.
        Source must not appear as its own dependent, and traversal
        must terminate."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "observation", [{
            "id": "obs_cycle", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "t", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        # Two claims forming a supersession cycle
        _write_records(d, "knowledge_claim", [
            {"id": "kc_a", "version": "1",
             "statement": "claim A", "supersedes": "kc_b",
             "knowledge_type": "scoped_finding",
             "source_evidence_refs": ["obs_cycle"],
             "derivation_method": "investigation",
             "applicability_conditions": "t", "exclusion_conditions": "n",
             "adjudication_status": "unadjudicated"},
            {"id": "kc_b", "version": "1",
             "statement": "claim B", "supersedes": "kc_a",
             "knowledge_type": "scoped_finding",
             "source_evidence_refs": ["obs_cycle"],
             "derivation_method": "investigation",
             "applicability_conditions": "t", "exclusion_conditions": "n",
             "adjudication_status": "unadjudicated"},
        ])
        acc = StoreAccessor(d)
        result = acc.impact("obs_cycle")
        all_ids = (
            {item["record"]["id"] for item in result["direct"]} |
            {item["record"]["id"] for item in result["transitive"]}
        )
        assert "obs_cycle" not in all_ids
        # Both claims should be found (they form a cycle between
        # themselves but both cite obs_cycle)
        assert "kc_a" in all_ids
        assert "kc_b" in all_ids


class TestImpactCompleteness:

    def test_unresolved_source_is_partial(self, tmp_path):
        """Missing source → partial (other records may still reference it)."""
        d = tmp_path / "store"
        d.mkdir()
        # A claim references a nonexistent observation
        _write_records(d, "knowledge_claim", [{
            "id": "kc_dangling", "version": "1",
            "statement": "claim referencing missing obs",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_missing"],
            "derivation_method": "investigation",
            "applicability_conditions": "t",
            "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(d)
        result = acc.impact("obs_missing")
        assert result["source"]["error"] == "unresolved"
        assert result["completeness"] == "partial"
        # Should still find the claim that references it
        direct_ids = {item["record"]["id"] for item in result["direct"]}
        assert "kc_dangling" in direct_ids

    def test_ambiguous_source_is_partial(self, tmp_path):
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "obs_amb", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }
        _write_records(a, "observation", [{**base, "value": "1"}])
        _write_records(b, "observation", [{**base, "value": "2"}])
        acc = StoreAccessor(a, b)
        result = acc.impact("obs_amb")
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

    def test_missing_decision_is_partial(self, tmp_path):
        """Missing downstream decision → partial."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "observation", [{
            "id": "obs_1", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "t", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        _write_records(d, "knowledge_claim", [{
            "id": "kc_1", "version": "1", "statement": "claim",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_1"],
            "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        _write_records(d, "knowledge_application", [{
            "id": "ka_1",
            "knowledge_claim_id": "kc_1",
            "knowledge_claim_version": "1",
            "target_decision_id": "dp_missing",  # doesn't exist
            "applicability_assessment": "applicable",
            "applicability_rationale": "matches",
            "action_influenced": "adopted",
            "revalidation_required": "no",
        }])
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        assert result["completeness"] == "partial"
        excluded_ids = {e["id"] for e in result["excluded"]}
        assert "dp_missing" in excluded_ids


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
        result = acc.impact("lc_obs_inv_minhash_hf02_9")
        direct_ids = {item["record"]["id"] for item in result["direct"]}
        assert "lc_kc_inv_minhash_hf02_13" in direct_ids
        assert "lc_kc_inv_minhash_hf02_14" in direct_ids
        assert result["completeness"] == "complete"

    def test_obs9_remaining_support_classified(self, acc):
        """Claims _13/_14 have refs both within and outside affected set."""
        result = acc.impact("lc_obs_inv_minhash_hf02_9")
        rs = result["remaining_support"]
        # _13 cites obs_9 (within) + obs_10 (outside)
        rs_13 = rs.get("lc_kc_inv_minhash_hf02_13", {})
        assert "lc_obs_inv_minhash_hf02_9" in rs_13.get(
            "within_affected", [])
        assert "lc_obs_inv_minhash_hf02_10" in rs_13.get(
            "outside_affected", [])
        # _14 cites obs_9 (within) + obs_10, obs_11 (outside)
        rs_14 = rs.get("lc_kc_inv_minhash_hf02_14", {})
        assert "lc_obs_inv_minhash_hf02_10" in rs_14.get(
            "outside_affected", [])
        assert "lc_obs_inv_minhash_hf02_11" in rs_14.get(
            "outside_affected", [])

    def test_obs9_does_not_affect_independent_claims(self, acc):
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
        result = acc.impact("lc_obs_inv_b64c658c224043a98acc_10")
        direct_ids = {item["record"]["id"] for item in result["direct"]}
        assert "lc_kc_inv_b64c658c224043a98acc_11" in direct_ids
        assert "lc_kc_inv_b64c658c224043a98acc_12" in direct_ids

    def test_obs10_no_outside_support(self, acc):
        """Both claims cite ONLY obs_10 — nothing outside affected set."""
        result = acc.impact("lc_obs_inv_b64c658c224043a98acc_10")
        for claim_id, rs in result["remaining_support"].items():
            assert len(rs["outside_affected"]) == 0, (
                f"{claim_id} should have no outside support")

    def test_complete_traversal(self, acc):
        result = acc.impact("lc_obs_inv_b64c658c224043a98acc_10")
        assert result["completeness"] == "complete"


# ===================================================================
# Regression: downstream traversal through decisions
# ===================================================================

class TestDownstreamTraversal:
    """Decisions reached via knowledge_applications must be enqueued
    for further traversal — their downstream interventions and
    observations are also potentially affected."""

    def test_application_only_path(self, tmp_path):
        """obs → claim → application → decision → intervention → obs_downstream.
        No evidence_known shortcut — decision reachable ONLY via application."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "observation", [{
            "id": "obs_root", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "t", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        _write_records(d, "knowledge_claim", [{
            "id": "kc_1", "version": "1", "statement": "finding",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_root"],
            "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        # Decision does NOT have obs_root in evidence_known
        _write_records(d, "decision_point", [{
            "id": "dp_downstream", "investigation_id": "inv_t",
            "sequence": 1, "objective": "choose",
            "evidence_known": [],  # NO direct evidence_known link
            "uncertainty_summary": "none",
            "eligible_actions": ["iv_downstream"],
            "selected_action": "iv_downstream",
            "selection_rationale": "based on kc_1",
            "selection_policy": "manual",
            "selection_policy_version": "1",
            "created_at": "2026-01-02T00:00:00Z",
        }])
        _write_records(d, "knowledge_application", [{
            "id": "ka_1",
            "knowledge_claim_id": "kc_1",
            "knowledge_claim_version": "1",
            "target_decision_id": "dp_downstream",
            "applicability_assessment": "applicable",
            "applicability_rationale": "matches",
            "action_influenced": "adopted",
            "revalidation_required": "no",
        }])
        _write_records(d, "intervention", [{
            "id": "iv_downstream", "investigation_id": "inv_t",
            "name": "run downstream", "intended_purpose": "verify",
            "fidelity": 2, "execution_status": "executed",
            "execution_provenance": "directly_observed",
            "decision_point_id": "dp_downstream",
            "actual_result": {"returncode": 0},
            "created_at": "2026-01-02T00:01:00Z",
        }])
        _write_records(d, "observation", [{
            "id": "obs_downstream", "investigation_id": "inv_t",
            "intervention_id": "iv_downstream",
            "measured_property": "downstream_val", "value": "99",
            "conditions": "t", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-02T00:02:00Z",
        }])

        acc = StoreAccessor(d)
        result = acc.impact("obs_root")
        all_ids = (
            {item["record"]["id"] for item in result["direct"]} |
            {item["record"]["id"] for item in result["transitive"]}
        )
        # The full chain must be traversed
        assert "kc_1" in all_ids
        assert "ka_1" in all_ids
        # Decision reached only via application
        decision_ids = {d["decision_id"]
                        for d in result["affected_decisions"]}
        assert "dp_downstream" in decision_ids
        # Downstream work beyond the decision must also be found
        assert "iv_downstream" in all_ids
        assert "obs_downstream" in all_ids


class TestCompletenessEdgeCases:

    def test_unresolvable_refs_make_partial(self, tmp_path):
        """Claims with unresolvable supporting refs → partial."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "observation", [{
            "id": "obs_1", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "t", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        _write_records(d, "knowledge_claim", [{
            "id": "kc_with_missing", "version": "1",
            "statement": "claim with one good and one missing ref",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_1", "obs_ghost"],
            "derivation_method": "investigation",
            "applicability_conditions": "t",
            "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(d)
        result = acc.impact("obs_1")
        assert result["completeness"] == "partial"
        rs = result["remaining_support"]["kc_with_missing"]
        assert "obs_ghost" in rs["unresolvable"]

    def test_raw_duplicate_concealed_edges(self, tmp_path):
        """Raw JSONL duplicates → partial even when the duplicate record
        is not in the affected set.  An overwritten claim may have
        referenced the queried observation, but its surviving entry
        does not — the dependency is invisible to the accessor."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "observation", [{
            "id": "obs_target", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "t", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        # Write a claim twice: first entry cites obs_target,
        # second entry (which overwrites) cites something else.
        path = d / "knowledge_claims.jsonl"
        kc_base = {
            "id": "kc_overwritten", "record_type": "knowledge_claim",
            "version": "1", "knowledge_type": "scoped_finding",
            "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        with path.open("w") as f:
            # Original: cites obs_target (this gets overwritten)
            f.write(json.dumps({
                **kc_base,
                "statement": "original citing obs_target",
                "source_evidence_refs": ["obs_target"],
            }) + "\n")
            # Surviving: cites something else
            f.write(json.dumps({
                **kc_base,
                "statement": "overwrite citing different ref",
                "source_evidence_refs": ["obs_other"],
            }) + "\n")

        acc = StoreAccessor(d)
        result = acc.impact("obs_target")
        # The surviving claim does NOT cite obs_target, so it won't
        # appear in direct dependents — but the overwritten entry did.
        # The accessor cannot know this, so it must report partial.
        assert result["completeness"] == "partial"
        concealed = [e for e in result["excluded"]
                     if "conceal" in e.get("reason", "")]
        assert len(concealed) >= 1
