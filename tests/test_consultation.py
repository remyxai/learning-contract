"""Tests for the consultation module."""
import json
import pytest
from pathlib import Path
from learning_contract.contract import Contract
from learning_contract.access import StoreAccessor
from learning_contract.consultation import ConsultationIndex, _keyword_score


@pytest.fixture
def store_with_claims(tmp_path):
    """Create a store with diverse knowledge claims for testing."""
    store_dir = tmp_path / "store"
    store_dir.mkdir()

    # Write claims directly as JSONL (Contract.add uses kwargs, not dicts)
    claims = [
        {"record_type": "knowledge_claim", "id": "kc_minmax_recall",
         "version": "1",
         "statement": "At the recommended settings, recall at the threshold is 40%",
         "category": "empirical",
         "established_scope": "datasketch 2.0.0, threshold=0.8",
         "exclusion_conditions": "other LSH implementations",
         "applicability_conditions": "any MinHashLSH configuration",
         "source_evidence_refs": ["obs_recall"],
         "adjudication_status": "unadjudicated"},
        {"record_type": "knowledge_claim", "id": "kc_conformal_quantile",
         "version": "1",
         "statement": "Conformal implementations commonly use the wrong quantile formula",
         "category": "empirical",
         "established_scope": "split conformal in PyTorch",
         "applicability_conditions": "any split conformal implementation",
         "adjudication_status": "unadjudicated"},
        {"record_type": "knowledge_claim", "id": "kc_vectorized_rng",
         "version": "1",
         "statement": "Vectorized sampling changes the RNG stream but preserves the distribution",
         "category": "empirical",
         "established_scope": "NumPy binomial sampling",
         "applicability_conditions": "any vectorization of sampling procedures",
         "adjudication_status": "unadjudicated"},
        {"record_type": "knowledge_claim", "id": "kc_unresolved",
         "version": "1",
         "statement": "A claim whose source evidence reference cannot be resolved",
         "category": "empirical",
         "source_evidence_refs": ["nonexistent_ref"],
         "adjudication_status": "unadjudicated"},
        {"record_type": "knowledge_claim", "id": "kc_superseded",
         "version": "1",
         "statement": "This finding has been superseded",
         "category": "empirical",
         "superseded_by": "kc_minmax_recall",
         "adjudication_status": "unadjudicated"},
    ]
    with open(store_dir / "knowledge_claims.jsonl", "w") as f:
        for c in claims:
            f.write(json.dumps(c) + "\n")

    obs = [
        {"record_type": "observation", "id": "obs_recall",
         "statement": "measured recall at threshold",
         "investigation_id": "inv_test", "intervention_id": "exec_1",
         "measured_property": "at_threshold_recall",
         "value": "0.399",
         "conditions": "threshold=0.8, datasketch 2.0.0",
         "instrument": "MinHashLSH insert+query",
         "provenance": "actor_reported",
         "created_at": "2026-12-24T00:00:00+00:00"},
    ]
    with open(store_dir / "observations.jsonl", "w") as f:
        for o in obs:
            f.write(json.dumps(o) + "\n")

    # The observation's intervention_id must resolve — support() reports a
    # dangling intervention as an error, which would surface in
    # evidence.unresolved.
    iv = [
        {"record_type": "intervention", "id": "exec_1",
         "investigation_id": "inv_test",
         "name": "direct_execution: MinHashLSH recall measurement",
         "intended_purpose": "measure recall at the configured threshold",
         "fidelity": 1,
         "execution_status": "executed",
         "actual_result": {"returncode": 0},
         "created_at": "2026-12-23T00:00:00+00:00",
         "outcome_available_at": "2026-12-23T00:05:00+00:00"},
    ]
    with open(store_dir / "interventions.jsonl", "w") as f:
        for i in iv:
            f.write(json.dumps(i) + "\n")

    return store_dir


@pytest.fixture
def accessor(store_with_claims):
    return StoreAccessor(store_with_claims)


@pytest.fixture
def index(accessor):
    return ConsultationIndex(accessor)


class TestConsultationIndex:
    def test_default_is_keyword(self, accessor):
        """ConsultationIndex without embedding_model uses keyword backend."""
        idx = ConsultationIndex(accessor)
        assert idx.backend_type == "keyword"
        # No embedding requested -> no diagnostic note
        assert idx.backend == "keyword"

    def test_excludes_superseded(self, index):
        ids = [c.get("id") for c in index._claims]
        assert "kc_superseded" not in ids
        assert "kc_minmax_recall" in ids

    def test_claim_count(self, index):
        assert index.claim_count == 4  # 5 total minus 1 superseded

    def test_backend_reports_correctly(self, index):
        assert index.backend == "keyword"

    def test_consult_returns_relevant(self, index):
        results = index.consult("What is the recall at the threshold?")
        assert len(results) > 0
        # The MinHash recall claim should be top-ranked
        top = results[0]
        assert "kc_minmax_recall" in top["claim"]["id"]
        assert top["score"] > 0.3
        assert top["backend"] == "keyword"

    def test_consult_returns_limitations(self, index):
        results = index.consult("MinHash recall at threshold")
        assert len(results) > 0
        top = results[0]
        assert "scope" in top["limitations"]
        assert "exclusions" in top["limitations"]
        assert "applicability" in top["limitations"]

    def test_consult_empty_on_unrelated(self, index):
        results = index.consult(
            "quantum entanglement in superconducting circuits",
            min_score=0.5)
        # With a high threshold, unrelated queries return empty
        assert len(results) == 0

    def test_consult_respects_top_k(self, index):
        results = index.consult(
            "recall conformal sampling vectorized", top_k=2, min_score=0.0)
        assert len(results) == 2

    def test_consult_empty_store(self, tmp_path):
        store_dir = tmp_path / "empty"
        store_dir.mkdir()
        acc = StoreAccessor(store_dir)
        idx = ConsultationIndex(acc)
        assert idx.claim_count == 0
        results = idx.consult("anything")
        assert results == []

    def test_rebuild(self, index, accessor, store_with_claims):
        """After adding a claim and rebuilding, the new claim is found."""
        with open(store_with_claims / "knowledge_claims.jsonl", "a") as f:
            f.write(json.dumps({
                "record_type": "knowledge_claim",
                "id": "kc_new",
                "version": "1",
                "statement": "A brand new finding about optimal transport",
                "category": "empirical",
                "adjudication_status": "unadjudicated",
            }) + "\n")
        new_acc = StoreAccessor(store_with_claims)
        new_idx = ConsultationIndex(new_acc)
        assert new_idx.claim_count == 5
        results = new_idx.consult("optimal transport", min_score=0.0)
        ids = [r["claim"]["id"] for r in results]
        assert "kc_new" in ids

    def test_evidence_dict_returned(self, index):
        """Every result carries a structured evidence dict."""
        results = index.consult("recall at threshold", min_score=0.0)
        assert len(results) > 0
        for r in results:
            assert set(r["evidence"].keys()) == {
                "summary", "source_refs", "resolved_count", "unresolved"}
        # The MinHash claim's observation ref resolves (plus the
        # observation's backing intervention, also counted)
        top = next(r for r in results
                   if r["claim"]["id"] == "kc_minmax_recall")
        assert top["evidence"]["source_refs"] == ["obs_recall"]
        assert top["evidence"]["resolved_count"] == 2
        assert top["evidence"]["unresolved"] == []
        assert top["evidence"]["summary"]
        assert "at_threshold_recall" in top["evidence"]["summary"]

    def test_evidence_unresolved_reported(self, index):
        """Claim refs that don't resolve are reported, not silently dropped."""
        results = index.consult("unresolved evidence reference", min_score=0.0)
        r = next(r for r in results if r["claim"]["id"] == "kc_unresolved")
        assert r["evidence"]["unresolved"] == [
            {"id": "nonexistent_ref", "error": "unresolved"}]
        assert r["evidence"]["resolved_count"] == 0
        assert r["evidence"]["summary"] is None

    def test_claim_version_in_result(self, index):
        """Results carry the claim's version field."""
        results = index.consult("recall at the threshold", min_score=0.0)
        assert len(results) > 0
        for r in results:
            assert "version" in r["claim"]
        top = next(r for r in results
                   if r["claim"]["id"] == "kc_minmax_recall")
        assert top["claim"]["version"] == "1"

    def test_source_refs_in_result(self, index):
        """Results carry the claim's source_evidence_refs."""
        results = index.consult("recall at the threshold", min_score=0.0)
        assert len(results) > 0
        top = next(r for r in results
                   if r["claim"]["id"] == "kc_minmax_recall")
        assert top["claim"]["source_evidence_refs"] == ["obs_recall"]


class TestKeywordFallback:
    def test_keyword_score_exact(self):
        assert _keyword_score("recall threshold", "recall at threshold") > 0.5

    def test_keyword_score_no_overlap(self):
        assert _keyword_score("quantum physics", "apple banana cherry") == 0.0

    def test_keyword_score_empty_query(self):
        assert _keyword_score("", "some text") == 0.0

    def test_keyword_fallback_works(self, accessor):
        """When embeddings are unavailable, keyword fallback still works."""
        # Force keyword mode by passing an invalid model name
        idx = ConsultationIndex(accessor, embedding_model="nonexistent")
        assert idx.backend_type == "keyword"
        # The backend property discloses why embeddings didn't activate
        assert idx.backend.startswith("keyword (")
        assert "failed" in idx.backend or "not available" in idx.backend
        results = idx.consult("recall threshold", min_score=0.0)
        assert len(results) > 0
        assert all(r["backend"] == "keyword" for r in results)


class TestRetrievalVerification:
    def test_offline_embedding_succeeds_when_cached(self, accessor):
        """Requesting an embedding model never downloads anything.

        With ``local_files_only=True`` the index either uses the cached
        model (embedding backend) or falls back to keyword matching — the
        model is NOT downloaded.  In environments where sentence-transformers
        is installed AND ``all-MiniLM-L6-v2`` is already in the local HF
        cache (as in the consultation CI job, which has the model cached from
        the consultation index usage), embedding retrieval must SUCCEED —
        silent fallback to keyword is a failure here, not an accommodation.
        """
        pytest.importorskip("sentence_transformers")
        idx = ConsultationIndex(accessor,
                                embedding_model="all-MiniLM-L6-v2")
        # The model must load from the local cache — no network, no fallback.
        assert idx.backend_type == "embedding", (
            f"expected embedding backend from local cache, got: {idx.backend}")
        results = idx.consult("recall threshold", min_score=0.0)
        assert len(results) > 0
        assert all(r["backend"] == "embedding" for r in results)

    def test_conflicting_records_excluded(self, tmp_path):
        """Claims with the same ID but conflicting content across stores are
        ambiguous; StoreAccessor.filter excludes them and ConsultationIndex
        inherits that behavior."""
        def write_claim(store_dir, statement, extra_id=None):
            store_dir.mkdir(parents=True, exist_ok=True)
            claims = [{"record_type": "knowledge_claim",
                       "id": "kc_conflict",
                       "version": "1",
                       "statement": statement,
                       "category": "empirical",
                       "adjudication_status": "unadjudicated"}]
            if extra_id:
                claims.append({"record_type": "knowledge_claim",
                               "id": extra_id,
                               "version": "1",
                               "statement": "A distinct finding about "
                                            "optimal transport maps",
                               "category": "empirical",
                               "adjudication_status": "unadjudicated"})
            with open(store_dir / "knowledge_claims.jsonl", "w") as f:
                for c in claims:
                    f.write(json.dumps(c) + "\n")

        store_a = tmp_path / "store_a"
        store_b = tmp_path / "store_b"
        # Same claim ID, different content -> cross-store conflict.
        write_claim(store_a, "Statement from store A", extra_id="kc_distinct")
        write_claim(store_b, "Statement from store B")

        acc = StoreAccessor(store_a, store_b)
        assert "kc_conflict" in acc._ambiguous_ids
        assert acc.filter("knowledge_claim", id="kc_conflict") == []

        idx = ConsultationIndex(acc)
        indexed_ids = [c["id"] for c in idx._claims]
        assert "kc_conflict" not in indexed_ids
        assert "kc_distinct" in indexed_ids

        results = idx.consult("statement from store", min_score=0.0)
        assert all(r["claim"]["id"] != "kc_conflict" for r in results)
        distinct = [r for r in results if r["claim"]["id"] == "kc_distinct"]
        assert distinct, "non-conflicting claim still retrievable"
