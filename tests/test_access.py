"""Tests for learning_contract.access — deterministic access operations.

Includes synthetic unit tests and campaign acceptance fixtures from
MinHash R4, Garak G0, G3, G4.
"""
import json
import pytest
from pathlib import Path

from learning_contract.access import StoreAccessor, ConflictError
from learning_contract.contract import Contract


# ===================================================================
# Helpers
# ===================================================================

def _write_records(store_dir: Path, rtype: str, records: list[dict]):
    """Write records to a JSONL file in the store directory."""
    path = store_dir / f"{rtype}s.jsonl"
    with path.open("a") as f:
        for rec in records:
            rec.setdefault("record_type", rtype)
            f.write(json.dumps(rec, sort_keys=True) + "\n")


def _make_basic_store(tmp_path: Path) -> Path:
    """Create a minimal store with an observation, intervention, claim,
    evidence, and evidence_validity."""
    d = tmp_path / "store"
    d.mkdir()

    _write_records(d, "intervention", [{
        "id": "iv_1", "investigation_id": "inv_test",
        "name": "run benchmark", "intended_purpose": "measure",
        "fidelity": 1, "execution_status": "executed",
        "execution_provenance": "directly_observed",
        "actual_result": {"returncode": 0},
        "created_at": "2026-01-01T00:00:00Z",
    }])

    _write_records(d, "observation", [{
        "id": "obs_1", "investigation_id": "inv_test",
        "intervention_id": "iv_1",
        "measured_property": "latency_ms", "value": "42",
        "conditions": "n=1000, seed=42",
        "instrument": "benchmark.py",
        "provenance": "directly_observed",
        "created_at": "2026-01-01T00:01:00Z",
    }])

    _write_records(d, "evidence", [{
        "id": "ev_design_1", "investigation_id": "inv_test",
        "kind": "design_document", "ref": "sha256:aaa",
        "description": "preregistration",
        "registered_by": "agent", "registered_at": "2026-01-01T00:00:00Z",
        "event": "committed",
    }])

    _write_records(d, "knowledge_claim", [
        {
            "id": "kc_1", "version": "1",
            "statement": "Latency is 42ms under test conditions",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_1"],
            "derivation_method": "investigation",
            "applicability_conditions": "n=1000, seed=42",
            "exclusion_conditions": "other configurations",
            "adjudication_status": "unadjudicated",
        },
        {
            "id": "kc_2", "version": "1",
            "statement": "Latency is dominated by network calls",
            "knowledge_type": "mechanism",
            "source_evidence_refs": ["obs_1", "ev_design_1"],
            "derivation_method": "investigation",
            "applicability_conditions": "systems with network dependencies",
            "exclusion_conditions": "local-only systems",
            "adjudication_status": "unadjudicated",
        },
    ])

    _write_records(d, "evidence_validity", [{
        "id": "evv_1",
        "evidence_ref": "obs_1",
        "applicable_versions": "v1",
        "applicable_environments": "Linux x86_64",
        "conditions": "n=1000",
        "known_since": "2026-01-01T00:02:00Z",
        "invalidation_reason": "if n changes significantly",
    }])

    return d


# ===================================================================
# Unit tests: resolve
# ===================================================================

class TestResolve:
    def test_resolve_observation(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        rec = acc.resolve("obs_1")
        assert rec is not None
        assert rec["measured_property"] == "latency_ms"

    def test_resolve_claim(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        rec = acc.resolve("kc_1")
        assert rec is not None
        assert "42ms" in rec["statement"]

    def test_resolve_missing(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        assert acc.resolve("nonexistent_id") is None

    def test_resolve_typed(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        result = acc.resolve_typed("obs_1")
        assert result is not None
        rec, rtype, path = result
        assert rtype == "observation"
        assert path == store

    def test_resolve_across_stores(self, tmp_path):
        (tmp_path / "a").mkdir()
        s1 = _make_basic_store(tmp_path / "a")
        s2 = tmp_path / "b"
        s2.mkdir()
        _write_records(s2, "observation", [{
            "id": "obs_b1", "investigation_id": "inv_b",
            "intervention_id": "iv_b1",
            "measured_property": "throughput", "value": "100",
            "conditions": "test", "instrument": "bench",
            "provenance": "directly_observed",
            "created_at": "2026-01-02T00:00:00Z",
        }])
        acc = StoreAccessor(s1, s2)
        assert acc.resolve("obs_1") is not None
        assert acc.resolve("obs_b1") is not None


# ===================================================================
# Unit tests: dependents
# ===================================================================

class TestDependents:
    def test_dependents_basic(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        deps = acc.dependents("obs_1")
        dep_ids = {d["record_id"] for d in deps}
        # kc_1 and kc_2 both cite obs_1 in source_evidence_refs
        assert "kc_1" in dep_ids
        assert "kc_2" in dep_ids
        # evv_1 cites obs_1 in evidence_ref
        assert "evv_1" in dep_ids

    def test_dependents_intervention(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        deps = acc.dependents("iv_1")
        dep_ids = {d["record_id"] for d in deps}
        # obs_1 cites iv_1 in intervention_id
        assert "obs_1" in dep_ids

    def test_dependents_empty(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        deps = acc.dependents("kc_1")  # nothing references kc_1
        # Only supersedes/superseded_by refs would show up
        assert len(deps) == 0


# ===================================================================
# Unit tests: support
# ===================================================================

class TestSupport:
    def test_support_chain(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        chain = acc.support("kc_1")
        assert chain["claim"]["id"] == "kc_1"
        assert len(chain["observations"]) == 1
        assert chain["observations"][0]["id"] == "obs_1"
        assert len(chain["interventions"]) == 1
        assert chain["interventions"][0]["id"] == "iv_1"
        assert len(chain["evidence_validity"]) == 1
        assert chain["evidence_validity"][0]["id"] == "evv_1"

    def test_support_missing_claim(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        chain = acc.support("nonexistent")
        assert chain["claim"]["error"] == "unresolved"

    def test_support_mixed_refs(self, tmp_path):
        """Claim citing both observations and evidence directly."""
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        chain = acc.support("kc_2")
        assert chain["claim"]["id"] == "kc_2"
        obs_ids = {o["id"] for o in chain["observations"] if "error" not in o}
        ev_ids = {e["id"] for e in chain["evidence"] if "error" not in e}
        assert "obs_1" in obs_ids
        assert "ev_design_1" in ev_ids


# ===================================================================
# Unit tests: filter
# ===================================================================

class TestFilter:
    def test_filter_exact(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        hits = acc.filter("knowledge_claim", knowledge_type="scoped_finding")
        assert len(hits) == 1
        assert hits[0]["id"] == "kc_1"

    def test_filter_contains(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        hits = acc.filter("knowledge_claim", statement__contains="network")
        assert len(hits) == 1
        assert hits[0]["id"] == "kc_2"

    def test_filter_excludes_superseded(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "knowledge_claim", [
            {"id": "kc_a", "version": "1", "statement": "old finding",
             "knowledge_type": "scoped_finding",
             "source_evidence_refs": [], "derivation_method": "investigation",
             "applicability_conditions": "test", "exclusion_conditions": "none",
             "adjudication_status": "unadjudicated", "superseded_by": "kc_b"},
            {"id": "kc_b", "version": "2", "statement": "new finding",
             "knowledge_type": "scoped_finding", "supersedes": "kc_a",
             "source_evidence_refs": [], "derivation_method": "investigation",
             "applicability_conditions": "test", "exclusion_conditions": "none",
             "adjudication_status": "unadjudicated"},
        ])
        acc = StoreAccessor(d)
        # Default: exclude superseded
        hits = acc.filter("knowledge_claim")
        assert len(hits) == 1
        assert hits[0]["id"] == "kc_b"
        # Override: include superseded
        hits = acc.filter("knowledge_claim", include_superseded=True)
        assert len(hits) == 2

    def test_filter_not(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        hits = acc.filter("knowledge_claim",
                          knowledge_type__not="mechanism")
        assert all(h["knowledge_type"] != "mechanism" for h in hits)


# ===================================================================
# Unit tests: validate
# ===================================================================

class TestValidate:
    def test_validate_clean(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        issues = acc.validate()
        errors = [i for i in issues if i["severity"] == "error"]
        assert len(errors) == 0, errors

    def test_validate_dangling_ref(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "knowledge_claim", [{
            "id": "kc_bad", "version": "1",
            "statement": "claim with dangling ref",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_nonexistent"],
            "derivation_method": "investigation",
            "applicability_conditions": "test",
            "exclusion_conditions": "none",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(d)
        issues = acc.validate()
        dangling = [i for i in issues if "dangling" in i["issue"]]
        assert len(dangling) >= 1
        assert "obs_nonexistent" in dangling[0]["issue"]

    def test_validate_supersession_cycle(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "knowledge_claim", [
            {"id": "kc_x", "version": "1", "statement": "X",
             "knowledge_type": "scoped_finding", "supersedes": "kc_y",
             "source_evidence_refs": [], "derivation_method": "investigation",
             "applicability_conditions": "t", "exclusion_conditions": "n",
             "adjudication_status": "unadjudicated"},
            {"id": "kc_y", "version": "1", "statement": "Y",
             "knowledge_type": "scoped_finding", "supersedes": "kc_x",
             "source_evidence_refs": [], "derivation_method": "investigation",
             "applicability_conditions": "t", "exclusion_conditions": "n",
             "adjudication_status": "unadjudicated"},
        ])
        acc = StoreAccessor(d)
        issues = acc.validate()
        cycles = [i for i in issues if "cycle" in i["issue"]]
        assert len(cycles) >= 1

    def test_validate_provenance_mismatch(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "intervention", [{
            "id": "iv_x", "investigation_id": "inv_t",
            "name": "run", "intended_purpose": "test",
            "fidelity": 1, "execution_status": "executed",
            "execution_provenance": "directly_observed",
            "actual_result": {"returncode": 0},
            "created_at": "2026-01-01T00:00:00Z",
        }])
        _write_records(d, "observation", [{
            "id": "obs_x", "investigation_id": "inv_t",
            "intervention_id": "iv_x",
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "actor_reported",  # weaker than parent
            "created_at": "2026-01-01T00:01:00Z",
        }])
        acc = StoreAccessor(d)
        issues = acc.validate()
        warnings = [i for i in issues if i["severity"] == "warning"]
        prov = [w for w in warnings if "provenance" in w["issue"]]
        assert len(prov) >= 1


# ===================================================================
# Campaign acceptance fixtures: MinHash R4
# ===================================================================

_FIXTURE_DIR = Path(__file__).parent / "fixtures"

MINHASH_STORES = [
    _FIXTURE_DIR / "minhash" / "a",
    _FIXTURE_DIR / "minhash" / "b",
    _FIXTURE_DIR / "minhash" / "c",
]


class TestMinHashR4:
    @pytest.fixture
    def acc(self):
        return StoreAccessor(*MINHASH_STORES)

    def test_dependents_obs9(self, acc):
        """MinHash R4: dependents of the boilerplate observation."""
        deps = acc.dependents("lc_obs_inv_minhash_hf02_9")
        claim_deps = [
            d for d in deps
            if d["record_type"] == "knowledge_claim"
            and d["field"] == "source_evidence_refs"
        ]
        claim_ids = sorted({d["record_id"] for d in claim_deps})
        assert claim_ids == [
            "lc_kc_inv_minhash_hf02_13",
            "lc_kc_inv_minhash_hf02_14",
        ]

    def test_independent_evidence(self, acc):
        """MinHash R4: B/C originated claims do NOT reference A's obs_9."""
        deps = acc.dependents("lc_obs_inv_minhash_hf02_9")
        dep_ids = {d["record_id"] for d in deps}
        # B-originated claims should not appear
        assert "lc_kc_inv_9033b376354345929570_11" not in dep_ids
        assert "lc_kc_inv_9033b376354345929570_12" not in dep_ids
        assert "lc_kc_inv_9033b376354345929570_13" not in dep_ids
        # C-originated claims should not appear
        assert "lc_kc_inv_33c4bada016e49f89478_16" not in dep_ids
        assert "lc_kc_inv_33c4bada016e49f89478_17" not in dep_ids
        assert "lc_kc_inv_33c4bada016e49f89478_18" not in dep_ids


# ===================================================================
# Campaign acceptance fixtures: Garak G0, G3, G4
# ===================================================================

GARAK_STORE = _FIXTURE_DIR / "garak"


class TestGarakCampaign:
    @pytest.fixture
    def acc(self):
        return StoreAccessor(GARAK_STORE)

    def test_g0_provenance_warning(self, acc):
        """Garak G0: the contaminated observation is structurally present but
        its content mismatch (conformal-prediction params on a bootstrap
        investigation) is a semantic defect, not a structural one.

        What validate() CAN detect: the observation references intervention
        exec_3 which exists and resolves. What it CANNOT detect without
        interpretation: that the observation's conditions (n_train=400,
        n_test=150) don't match the intervention's instrument scope.

        This test verifies that validate() runs cleanly on the garak store
        (no structural errors) — the semantic defect is correctly outside
        its scope."""
        issues = acc.validate()
        errors = [i for i in issues if i["severity"] == "error"]
        # No structural errors — refs resolve, schema is valid
        assert len(errors) == 0, f"Unexpected structural errors: {errors}"
        # The observation IS present and resolvable
        obs = acc.resolve("lc_obs_inv_b64c658c224043a98acc_10")
        assert obs is not None
        # Its intervention ref resolves
        iv = acc.resolve(obs["intervention_id"])
        assert iv is not None
        # Content mismatch is detectable but requires interpretation:
        # obs.conditions has "n_train=400" which doesn't match the
        # benchmark instrument — this is what the G0 agent caught
        assert "n_train" in obs["conditions"]  # the contamination marker

    def test_g3_filter_supersession(self, acc):
        """Garak G3: filter for bit-identical returns only v2 (not superseded v1)."""
        hits = acc.filter("knowledge_claim",
                          statement__contains="bit-identical")
        assert len(hits) == 1
        assert hits[0]["id"] == "lc_kc_inv_b64c658c224043a98acc_12"
        assert hits[0]["version"] == "2"

    def test_g4_support_chain(self, acc):
        """Garak G4: support chain traces only explicitly recorded references.

        The graph records:
          claim _12 → obs _10 → intervention exec_3 → governing_design design_1

        The governing_design is the committed experimental design (design_1),
        NOT the benchmark artifact (evidence _4 / rung1_benchmark.json).
        Evidence _4 is registered in the store but is not reachable through
        the recorded reference chain from claim _12.

        This distinction matters: the Garak G4 round exposed under-citation
        (reproducibility_check.json wasn't registered at all). We must not
        compensate by inferring relationships that aren't recorded.
        """
        chain = acc.support("lc_kc_inv_b64c658c224043a98acc_12")
        assert chain["claim"]["id"] == "lc_kc_inv_b64c658c224043a98acc_12"
        # Observation _10 is cited by the claim
        obs_ids = [o["id"] for o in chain["observations"] if "error" not in o]
        assert "lc_obs_inv_b64c658c224043a98acc_10" in obs_ids
        # Intervention exec_3 is cited by observation _10
        iv_ids = [i["id"] for i in chain["interventions"] if "error" not in i]
        assert "lc_iv_inv_b64c658c224043a98acc_exec_3" in iv_ids
        # Evidence: traversal reaches design_1 (committed design) via
        # governing_design — NOT _4 (rung1_benchmark.json)
        ev_ids = [e["id"] for e in chain["evidence"] if "error" not in e]
        assert "lc_ev_inv_b64c658c224043a98acc_design_1" in ev_ids
        # _4 (rung1_benchmark.json) is NOT reachable — it has no recorded
        # reference path from claim _12
        assert "lc_ev_inv_b64c658c224043a98acc_4" not in ev_ids

    def test_g4_unregistered_artifact(self, acc):
        """Garak G4: reproducibility_check.json is NOT in the evidence store."""
        chain = acc.support("lc_kc_inv_b64c658c224043a98acc_12")
        ev_descriptions = [
            e.get("description", "")
            for e in chain["evidence"]
            if "error" not in e
        ]
        # No evidence record mentions reproducibility_check
        for desc in ev_descriptions:
            assert "reproducibility" not in desc.lower(), (
                f"reproducibility_check.json should NOT be registered: {desc}"
            )


# ===================================================================
# Regression tests for PR-1 review corrections
# ===================================================================

class TestSupersessionSemantics:
    """Issue A: supersession uses incoming `supersedes` references, not
    just `superseded_by` fields.  Must work across stores."""

    def test_cross_store_supersession(self, tmp_path):
        """Claim in store A superseded by claim in store C via `supersedes`."""
        a = tmp_path / "store_a"
        a.mkdir()
        c = tmp_path / "store_c"
        c.mkdir()
        _write_records(a, "knowledge_claim", [{
            "id": "kc_old", "version": "1", "statement": "old finding",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
            # Note: NO superseded_by field here — store A is unchanged.
        }])
        _write_records(c, "knowledge_claim", [{
            "id": "kc_new", "version": "2", "statement": "new finding",
            "knowledge_type": "scoped_finding",
            "supersedes": "kc_old",  # Points back to store A's claim
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(a, c)
        # kc_old should be treated as superseded even though its own record
        # has no superseded_by field — the supersession is established by
        # kc_new's `supersedes` in a different store.
        hits = acc.filter("knowledge_claim")
        ids = {h["id"] for h in hits}
        assert "kc_new" in ids
        assert "kc_old" not in ids, (
            "kc_old should be excluded: superseded by kc_new via cross-store "
            "`supersedes` reference"
        )

    def test_include_superseded_override(self, tmp_path):
        """include_superseded=True returns both old and new claims."""
        a = tmp_path / "store_a"
        a.mkdir()
        c = tmp_path / "store_c"
        c.mkdir()
        _write_records(a, "knowledge_claim", [{
            "id": "kc_old", "version": "1", "statement": "old",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        _write_records(c, "knowledge_claim", [{
            "id": "kc_new", "version": "2", "statement": "new",
            "knowledge_type": "scoped_finding", "supersedes": "kc_old",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(a, c)
        hits = acc.filter("knowledge_claim", include_superseded=True)
        assert len(hits) == 2


class TestConflictDetection:
    """Issue B: resolve must not silently select conflicting records."""

    def test_identical_copies_deduplicate(self, tmp_path):
        """Same record in two stores with identical content → no error."""
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        rec = {
            "id": "kc_shared", "version": "1", "statement": "shared finding",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [rec])
        _write_records(b, "knowledge_claim", [rec])
        acc = StoreAccessor(a, b)
        # Should not raise
        result = acc.resolve("kc_shared")
        assert result is not None
        assert result["statement"] == "shared finding"

    def test_conflicting_content_raises(self, tmp_path):
        """Same ID with different content across stores → ConflictError."""
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "kc_conflict", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base, "statement": "version A"}])
        _write_records(b, "knowledge_claim", [{**base, "statement": "version B"}])
        acc = StoreAccessor(a, b)
        with pytest.raises(ConflictError, match="conflicting content"):
            acc.resolve("kc_conflict")

    def test_conflicting_content_reported_by_validate(self, tmp_path):
        """Conflicting records are always reported by validate()."""
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "kc_c", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base, "statement": "A"}])
        _write_records(b, "knowledge_claim", [{**base, "statement": "B"}])
        acc = StoreAccessor(a, b)
        issues = acc.validate()
        conflicts = [i for i in issues if "conflict" in i["issue"]]
        assert len(conflicts) >= 1

    def test_resolve_with_type_filter(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        # obs_1 is an observation, not a knowledge_claim
        assert acc.resolve("obs_1", record_type="observation") is not None
        assert acc.resolve("obs_1", record_type="knowledge_claim") is None

    def test_resolve_with_version_filter(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "knowledge_claim", [{
            "id": "kc_v", "version": "2", "statement": "v2",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(d)
        assert acc.resolve("kc_v", version="2") is not None
        assert acc.resolve("kc_v", version="1") is None

    def test_conflicts_in_validate(self, tmp_path):
        """Cross-store conflicts appear in validate() output."""
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "kc_x", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base, "statement": "A"}])
        _write_records(b, "knowledge_claim", [{**base, "statement": "B"}])
        acc = StoreAccessor(a, b)
        issues = acc.validate()
        conflicts = [i for i in issues if "cross-store conflict" in i["issue"]]
        assert len(conflicts) >= 1


class TestKnowledgeApplicationVersionCheck:
    """Issue D: every KnowledgeApplication must be checked against its
    referenced claim version (regression for Contract.validate loop-scoping)."""

    def test_every_application_checked(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "knowledge_claim", [{
            "id": "kc_1", "version": "2", "statement": "current",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        _write_records(d, "decision_point", [
            {"id": "dp_1", "investigation_id": "inv_t", "sequence": 1,
             "objective": "test", "evidence_known": [],
             "uncertainty_summary": "none",
             "eligible_actions": {"status": "unknown"},
             "selected_action": {"status": "unknown"},
             "selection_rationale": {"status": "unknown"},
             "selection_policy": "manual", "selection_policy_version": "1",
             "created_at": "2026-01-01T00:00:00Z"},
            {"id": "dp_2", "investigation_id": "inv_t", "sequence": 2,
             "objective": "test2", "evidence_known": [],
             "uncertainty_summary": "none",
             "eligible_actions": {"status": "unknown"},
             "selected_action": {"status": "unknown"},
             "selection_rationale": {"status": "unknown"},
             "selection_policy": "manual", "selection_policy_version": "1",
             "created_at": "2026-01-01T00:01:00Z"},
        ])
        # First application: correct version
        # Second application: WRONG version (should be caught)
        _write_records(d, "knowledge_application", [
            {"id": "ka_1", "knowledge_claim_id": "kc_1",
             "knowledge_claim_version": "2",  # correct
             "target_decision_id": "dp_1",
             "applicability_assessment": "applicable",
             "applicability_rationale": "matches",
             "action_influenced": "adopted",
             "revalidation_required": "no"},
            {"id": "ka_2", "knowledge_claim_id": "kc_1",
             "knowledge_claim_version": "1",  # WRONG — claim is v2
             "target_decision_id": "dp_2",
             "applicability_assessment": "applicable",
             "applicability_rationale": "matches",
             "action_influenced": "adopted",
             "revalidation_required": "no"},
        ])
        acc = StoreAccessor(d)
        issues = acc.validate()
        version_issues = [i for i in issues if "version mismatch" in i["issue"]]
        # Must catch ka_2's mismatch (not just check the last application)
        assert len(version_issues) >= 1
        assert any("ka_2" in i["record_id"] for i in version_issues)
        # ka_1 should NOT appear in version issues
        assert not any("ka_1" in i["record_id"] for i in version_issues)


class TestIntraStoreDuplicates:
    """Issue E: duplicate raw JSONL entries within a single store should
    be detected, since Contract._load silently keeps only the last."""

    def test_duplicate_detected(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        # Write two records with the same ID directly to JSONL
        path = d / "knowledge_claims.jsonl"
        rec = {
            "id": "kc_dup", "record_type": "knowledge_claim",
            "version": "1", "statement": "first",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        with path.open("w") as f:
            f.write(json.dumps(rec) + "\n")
            rec2 = {**rec, "statement": "second (overwrites first)"}
            f.write(json.dumps(rec2) + "\n")
        acc = StoreAccessor(d)
        issues = acc.validate()
        dup_issues = [i for i in issues if "duplicate ID" in i["issue"]]
        assert len(dup_issues) >= 1
        assert dup_issues[0]["record_id"] == "kc_dup"


class TestTypedReferenceValidation:
    """Issue 2 (PR review): validate must enforce target types, not just
    existence.  Reuses Contract's reference semantics across stores."""

    def test_observation_must_reference_intervention(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        # observation references a knowledge_claim instead of an intervention
        _write_records(d, "knowledge_claim", [{
            "id": "kc_1", "version": "1", "statement": "finding",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        _write_records(d, "observation", [{
            "id": "obs_bad", "investigation_id": "inv_t",
            "intervention_id": "kc_1",  # WRONG type — should be intervention
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        acc = StoreAccessor(d)
        issues = acc.validate()
        type_errors = [i for i in issues
                       if "expected" in i.get("issue", "")
                       and "intervention" in i["issue"]]
        assert len(type_errors) >= 1

    def test_superseded_by_must_be_same_type(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "observation", [{
            "id": "obs_1", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
            "superseded_by": "kc_wrong_type",
        }])
        _write_records(d, "knowledge_claim", [{
            "id": "kc_wrong_type", "version": "1", "statement": "wrong",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(d)
        issues = acc.validate()
        type_errors = [i for i in issues
                       if "superseded_by" in i.get("issue", "")
                       and "observation" in i["issue"]]
        assert len(type_errors) >= 1


class TestConflictSafeTraversal:
    """Issue 1 (PR review): internal traversal must not silently select
    conflicting records.  Identical copies are fine; conflicts produce
    explicit ambiguity markers."""

    def test_support_with_conflicting_claim(self, tmp_path):
        """support() on a conflicting claim returns an ambiguity marker."""
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "kc_c", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base, "statement": "A"}])
        _write_records(b, "knowledge_claim", [{**base, "statement": "B"}])
        acc = StoreAccessor(a, b)
        chain = acc.support("kc_c")
        # The claim should be reported as ambiguous, not silently selected
        assert chain["claim"]["error"] == "ambiguous"

    def test_support_with_identical_copies_ok(self, tmp_path):
        """support() works fine with identical copies across stores."""
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        _write_records(a, "observation", [{
            "id": "obs_shared", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        _write_records(b, "observation", [{
            "id": "obs_shared", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        rec = {
            "id": "kc_ok", "version": "1", "statement": "finding",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_shared"],
            "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [rec])
        acc = StoreAccessor(a, b)
        chain = acc.support("kc_ok")
        # No error — identical copies resolve cleanly
        assert "error" not in chain["claim"]
        assert chain["observations"][0]["id"] == "obs_shared"

    def test_filter_excludes_conflicting_records(self, tmp_path):
        """filter() excludes records with conflicting content."""
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "kc_c", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base, "statement": "A"}])
        _write_records(b, "knowledge_claim", [{**base, "statement": "B"}])
        # Also add a clean record
        _write_records(a, "knowledge_claim", [{
            "id": "kc_clean", "version": "1", "statement": "clean",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }])
        acc = StoreAccessor(a, b)
        hits = acc.filter("knowledge_claim")
        ids = {h["id"] for h in hits}
        assert "kc_clean" in ids
        assert "kc_c" not in ids  # excluded due to conflict

    def test_resolve_typed_raises_on_conflict(self, tmp_path):
        """resolve_typed() raises on conflicting records."""
        from learning_contract.access import ConflictError
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "kc_c", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base, "statement": "A"}])
        _write_records(b, "knowledge_claim", [{**base, "statement": "B"}])
        acc = StoreAccessor(a, b)
        with pytest.raises(ConflictError):
            acc.resolve_typed("kc_c")


class TestDeepCopy:
    """Issue 4 (PR review): returned records must be defensive deep copies
    so callers cannot mutate the accessor's internal state."""

    def test_resolve_returns_deep_copy(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        rec = acc.resolve("obs_1")
        # Mutate the returned record
        rec["conditions"] = "MUTATED"
        # Internal state should be unchanged
        rec2 = acc.resolve("obs_1")
        assert rec2["conditions"] == "n=1000, seed=42"

    def test_filter_returns_deep_copies(self, tmp_path):
        store = _make_basic_store(tmp_path)
        acc = StoreAccessor(store)
        hits = acc.filter("knowledge_claim")
        hits[0]["statement"] = "MUTATED"
        hits2 = acc.filter("knowledge_claim")
        assert "MUTATED" not in hits2[0]["statement"]


class TestCentralizedAmbiguity:
    """Final review: all access paths refuse ambiguous records consistently."""

    def _make_ambiguous_stores(self, tmp_path):
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        base = {
            "id": "kc_amb", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base, "statement": "A"}])
        _write_records(b, "knowledge_claim", [{**base, "statement": "B"}])
        # Also add a clean observation that references the ambiguous claim
        _write_records(a, "observation", [{
            "id": "obs_clean", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        return a, b

    def test_resolve_raises(self, tmp_path):
        a, b = self._make_ambiguous_stores(tmp_path)
        acc = StoreAccessor(a, b)
        with pytest.raises(ConflictError):
            acc.resolve("kc_amb")

    def test_resolve_typed_raises(self, tmp_path):
        a, b = self._make_ambiguous_stores(tmp_path)
        acc = StoreAccessor(a, b)
        with pytest.raises(ConflictError):
            acc.resolve_typed("kc_amb")

    def test_dependents_excludes_ambiguous_sources(self, tmp_path):
        """References FROM an ambiguous record are excluded."""
        a = tmp_path / "a"
        a.mkdir()
        b = tmp_path / "b"
        b.mkdir()
        # obs_1 is clean
        _write_records(a, "observation", [{
            "id": "obs_target", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        # Two conflicting claims both cite obs_target
        base = {
            "id": "kc_amb", "version": "1",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": ["obs_target"],
            "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        _write_records(a, "knowledge_claim", [{**base, "statement": "A"}])
        _write_records(b, "knowledge_claim", [{**base, "statement": "B"}])
        acc = StoreAccessor(a, b)
        deps = acc.dependents("obs_target")
        # The ambiguous claim should NOT appear in dependents
        dep_ids = {d["record_id"] for d in deps}
        assert "kc_amb" not in dep_ids

    def test_filter_excludes_ambiguous(self, tmp_path):
        a, b = self._make_ambiguous_stores(tmp_path)
        acc = StoreAccessor(a, b)
        hits = acc.filter("knowledge_claim")
        ids = {h["id"] for h in hits}
        assert "kc_amb" not in ids

    def test_support_marks_ambiguous(self, tmp_path):
        a, b = self._make_ambiguous_stores(tmp_path)
        acc = StoreAccessor(a, b)
        chain = acc.support("kc_amb")
        assert chain["claim"]["error"] == "ambiguous"

    def test_raw_duplicate_is_ambiguous(self, tmp_path):
        """Intra-store raw duplicate is treated as ambiguous by all paths."""
        d = tmp_path / "store"
        d.mkdir()
        path = d / "knowledge_claims.jsonl"
        rec = {
            "id": "kc_dup", "record_type": "knowledge_claim",
            "version": "1", "statement": "first",
            "knowledge_type": "scoped_finding",
            "source_evidence_refs": [], "derivation_method": "investigation",
            "applicability_conditions": "t", "exclusion_conditions": "n",
            "adjudication_status": "unadjudicated",
        }
        with path.open("w") as f:
            f.write(json.dumps(rec) + "\n")
            f.write(json.dumps({**rec, "statement": "second"}) + "\n")
        acc = StoreAccessor(d)
        # resolve raises
        with pytest.raises(ConflictError):
            acc.resolve("kc_dup")
        # filter excludes
        hits = acc.filter("knowledge_claim")
        assert not any(h["id"] == "kc_dup" for h in hits)
        # validate reports
        issues = acc.validate()
        assert any("duplicate" in i["issue"] for i in issues)

    def test_validate_reports_ambiguous(self, tmp_path):
        a, b = self._make_ambiguous_stores(tmp_path)
        acc = StoreAccessor(a, b)
        issues = acc.validate()
        conflicts = [i for i in issues if "conflict" in i["issue"]]
        assert len(conflicts) >= 1


class TestCommittedDesignTimestamp:
    """Final review: missing committed-design timestamps must trigger error."""

    def test_missing_registered_at_on_design(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "evidence", [{
            "id": "ev_design", "investigation_id": "inv_t",
            "kind": "design_document", "event": "committed",
            "ref": "sha256:aaa", "description": "prereg",
            "registered_by": "agent",
            # NO registered_at — should trigger error
        }])
        _write_records(d, "intervention", [{
            "id": "iv_1", "investigation_id": "inv_t",
            "name": "run", "intended_purpose": "test",
            "fidelity": 1, "execution_status": "executed",
            "execution_provenance": "directly_observed",
            "governing_design": "ev_design",
            "actual_result": {"returncode": 0},
            "created_at": "2026-01-01T00:00:00Z",
        }])
        acc = StoreAccessor(d)
        issues = acc.validate()
        ts_issues = [i for i in issues if "no registered_at" in i["issue"]]
        assert len(ts_issues) >= 1

    def test_missing_created_at_on_governed_record(self, tmp_path):
        """Both timestamps must exist for temporal precedence check."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "evidence", [{
            "id": "ev_design", "investigation_id": "inv_t",
            "kind": "design_document", "event": "committed",
            "ref": "sha256:aaa", "description": "prereg",
            "registered_by": "agent",
            "registered_at": "2026-01-01T00:00:00Z",
        }])
        _write_records(d, "intervention", [{
            "id": "iv_1", "investigation_id": "inv_t",
            "name": "run", "intended_purpose": "test",
            "fidelity": 1, "execution_status": "executed",
            "execution_provenance": "directly_observed",
            "governing_design": "ev_design",
            "actual_result": {"returncode": 0},
            # NO created_at — should trigger error
        }])
        acc = StoreAccessor(d)
        issues = acc.validate()
        ts_issues = [i for i in issues
                     if "no created_at" in i.get("issue", "")]
        assert len(ts_issues) >= 1


class TestDanglingSuperseededBy:
    """Final review: dangling superseded_by references must be caught."""

    def test_dangling_superseded_by(self, tmp_path):
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "observation", [{
            "id": "obs_1", "investigation_id": "inv_t",
            "intervention_id": "iv_nonexistent",
            "measured_property": "val", "value": "1",
            "conditions": "test", "instrument": "tool",
            "provenance": "directly_observed",
            "created_at": "2026-01-01T00:00:00Z",
            "superseded_by": "obs_nonexistent",
        }])
        acc = StoreAccessor(d)
        issues = acc.validate()
        dangling = [i for i in issues if "dangling superseded_by" in i["issue"]]
        assert len(dangling) >= 1


class TestSupportWrongType:
    """Final review: support() reports wrong-type references explicitly."""

    def test_wrong_type_in_source_evidence_refs(self, tmp_path):
        """source_evidence_refs pointing to a knowledge_claim produces
        a wrong_type diagnostic, not silent omission."""
        d = tmp_path / "store"
        d.mkdir()
        _write_records(d, "knowledge_claim", [
            {"id": "kc_target", "version": "1",
             "statement": "target claim referenced as evidence",
             "knowledge_type": "scoped_finding",
             "source_evidence_refs": [], "derivation_method": "investigation",
             "applicability_conditions": "t", "exclusion_conditions": "n",
             "adjudication_status": "unadjudicated"},
            {"id": "kc_referrer", "version": "1",
             "statement": "claim citing another claim as evidence",
             "knowledge_type": "scoped_finding",
             "source_evidence_refs": ["kc_target"],  # wrong type
             "derivation_method": "investigation",
             "applicability_conditions": "t", "exclusion_conditions": "n",
             "adjudication_status": "unadjudicated"},
        ])
        acc = StoreAccessor(d)
        chain = acc.support("kc_referrer")
        # kc_target is neither observation nor evidence — must get a
        # wrong_type diagnostic, not silent omission
        wrong = [r for r in chain["observations"]
                 if r.get("error") == "wrong_type"]
        assert len(wrong) == 1
        assert wrong[0]["id"] == "kc_target"
        assert "knowledge_claim" in wrong[0]["detail"]


