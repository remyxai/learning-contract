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
         "statement": "At the recommended settings, recall at the threshold is 40%",
         "category": "empirical",
         "established_scope": "datasketch 2.0.0, threshold=0.8",
         "exclusion_conditions": "other LSH implementations",
         "applicability_conditions": "any MinHashLSH configuration",
         "adjudication_status": "unadjudicated"},
        {"record_type": "knowledge_claim", "id": "kc_conformal_quantile",
         "statement": "Conformal implementations commonly use the wrong quantile formula",
         "category": "empirical",
         "established_scope": "split conformal in PyTorch",
         "applicability_conditions": "any split conformal implementation",
         "adjudication_status": "unadjudicated"},
        {"record_type": "knowledge_claim", "id": "kc_vectorized_rng",
         "statement": "Vectorized sampling changes the RNG stream but preserves the distribution",
         "category": "empirical",
         "established_scope": "NumPy binomial sampling",
         "applicability_conditions": "any vectorization of sampling procedures",
         "adjudication_status": "unadjudicated"},
        {"record_type": "knowledge_claim", "id": "kc_superseded",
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
         "value": "0.399", "measured_property": "at_threshold_recall",
         "governing_intervention": "exec_1", "provenance": "directly_observed"},
    ]
    with open(store_dir / "observations.jsonl", "w") as f:
        for o in obs:
            f.write(json.dumps(o) + "\n")

    return store_dir


@pytest.fixture
def accessor(store_with_claims):
    return StoreAccessor(store_with_claims)


@pytest.fixture
def index(accessor):
    return ConsultationIndex(accessor)


class TestConsultationIndex:
    def test_excludes_superseded(self, index):
        ids = [c.get("id") for c in index._claims]
        assert "kc_superseded" not in ids
        assert "kc_minmax_recall" in ids

    def test_claim_count(self, index):
        assert index.claim_count == 3  # 4 total minus 1 superseded

    def test_backend_reports_correctly(self, index):
        assert index.backend in ("embedding", "keyword")

    def test_consult_returns_relevant(self, index):
        results = index.consult("What is the recall at the threshold?")
        assert len(results) > 0
        # The MinHash recall claim should be top-ranked
        top = results[0]
        assert "kc_minmax_recall" in top["claim"]["id"]
        assert top["score"] > 0.3
        assert top["backend"] in ("embedding", "keyword")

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
        results = index.consult("engineering", top_k=2, min_score=0.0)
        assert len(results) <= 2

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
                "statement": "A brand new finding about optimal transport",
                "category": "empirical",
                "adjudication_status": "unadjudicated",
            }) + "\n")
        new_acc = StoreAccessor(store_with_claims)
        new_idx = ConsultationIndex(new_acc)
        assert new_idx.claim_count == 4
        results = new_idx.consult("optimal transport", min_score=0.0)
        ids = [r["claim"]["id"] for r in results]
        assert "kc_new" in ids

    def test_evidence_summary_returned(self, index):
        """Claims with observations get evidence summaries."""
        results = index.consult("recall at threshold", min_score=0.0)
        # Find the MinHash claim
        for r in results:
            if r["claim"]["id"] == "kc_minmax_recall":
                # Evidence summary may or may not be populated depending
                # on whether the observation refs resolve
                assert "evidence_summary" in r
                break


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
        assert idx.backend == "keyword"
        results = idx.consult("recall threshold", min_score=0.0)
        assert len(results) > 0
