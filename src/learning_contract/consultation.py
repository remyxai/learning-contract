"""Optional consultation module for uncertainty-triggered knowledge retrieval.

Provides embedding-based semantic search over LC knowledge claims,
accessed through the MCP adapter as lc_consult and lc_what_do_we_know.

Requires: learning-contract[consult] (adds sentence-transformers).
Falls back to keyword matching when embeddings are unavailable.

Does not certify applicability. Similarity is a retrieval signal,
not evidence that a finding transfers to the current context.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .access import StoreAccessor


def _keyword_score(query: str, text: str) -> float:
    """Simple keyword overlap score (fallback when embeddings unavailable)."""
    query_words = set(re.findall(r'\w{3,}', query.lower()))
    text_words = set(re.findall(r'\w{3,}', text.lower()))
    if not query_words:
        return 0.0
    return len(query_words & text_words) / len(query_words)


class ConsultationIndex:
    """In-memory index for uncertainty-triggered knowledge consultation.

    Builds over non-superseded knowledge claims from a StoreAccessor.
    Uses embedding similarity when sentence-transformers is available,
    falls back to keyword matching otherwise.

    The index is built once at construction. Call rebuild() after
    adding new claims to the underlying stores.
    """

    def __init__(self, accessor: StoreAccessor,
                 embedding_model: str = "all-MiniLM-L6-v2"):
        self._accessor = accessor
        self._embedding_model_name = embedding_model
        self._claims: list[dict] = []
        self._embeddings = None  # numpy array or None
        self._model = None
        self._embedding_available = False
        self._build()

    def _build(self):
        """Index all non-superseded knowledge claims."""
        all_claims = self._accessor.filter("knowledge_claim")
        self._claims = [
            deepcopy(c) for c in all_claims
            if not c.get("superseded_by")
        ]

        if not self._claims:
            return

        # Try to build embeddings
        try:
            self._build_embeddings()
            self._embedding_available = True
        except (ImportError, Exception):
            self._embedding_available = False

    def _build_embeddings(self):
        """Build embedding vectors for all indexed claims."""
        from sentence_transformers import SentenceTransformer
        import numpy as np

        if self._model is None:
            self._model = SentenceTransformer(self._embedding_model_name)

        texts = [self._claim_text(c) for c in self._claims]
        self._embeddings = self._model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False)

    def _claim_text(self, claim: dict) -> str:
        """Build the embeddable text for a claim."""
        parts = [claim.get("statement", "")]
        scope = claim.get("established_scope",
                          claim.get("scope_conditions", ""))
        if scope:
            parts.append(f"Scope: {scope}")
        applies = claim.get("applicability_conditions", "")
        if applies:
            parts.append(f"Applies when: {applies}")
        return " | ".join(parts)

    def rebuild(self):
        """Rebuild the index after store changes."""
        self._build()

    @property
    def claim_count(self) -> int:
        return len(self._claims)

    @property
    def backend(self) -> str:
        return "embedding" if self._embedding_available else "keyword"

    def consult(self, uncertainty: str, *,
                top_k: int = 5,
                min_score: float = 0.3) -> list[dict]:
        """Query for knowledge relevant to a specific engineering uncertainty.

        Args:
            uncertainty: Natural-language description of the uncertainty.
            top_k: Maximum results to return.
            min_score: Minimum similarity/relevance threshold.

        Returns:
            List of candidate findings, each containing:
              - claim: the full claim record
              - score: retrieval score (similarity or keyword overlap)
              - backend: "embedding" or "keyword"
              - evidence_summary: concise description of supporting evidence
              - limitations: scope and exclusion conditions

            Empty list if nothing exceeds the threshold.
            Scores indicate retrieval relevance, NOT applicability.
        """
        if not self._claims:
            return []

        scored = self._score_claims(uncertainty)
        scored.sort(key=lambda x: x[1], reverse=True)

        results = []
        for claim, score in scored[:top_k * 2]:  # oversample then filter
            if score < min_score:
                continue
            if len(results) >= top_k:
                break

            # Build evidence summary via StoreAccessor
            claim_id = claim.get("id", claim.get("record_id", ""))
            evidence_summary = self._get_evidence_summary(claim_id)

            results.append({
                "claim": {
                    "id": claim_id,
                    "statement": claim.get("statement", ""),
                    "category": claim.get("category", ""),
                    "adjudication_status": claim.get(
                        "adjudication_status", ""),
                },
                "score": round(score, 4),
                "backend": self.backend,
                "evidence_summary": evidence_summary,
                "limitations": {
                    "scope": claim.get("established_scope",
                                       claim.get("scope_conditions", "")),
                    "exclusions": claim.get("exclusion_conditions", ""),
                    "applicability": claim.get(
                        "applicability_conditions", ""),
                },
            })

        return results

    def _score_claims(self, query: str) -> list[tuple[dict, float]]:
        """Score all claims against a query."""
        if self._embedding_available and self._embeddings is not None:
            return self._score_by_embedding(query)
        return self._score_by_keyword(query)

    def _score_by_embedding(self, query: str) -> list[tuple[dict, float]]:
        import numpy as np
        query_emb = self._model.encode(query, normalize_embeddings=True)
        scores = np.dot(self._embeddings, query_emb)
        return [(claim, float(scores[i]))
                for i, claim in enumerate(self._claims)]

    def _score_by_keyword(self, query: str) -> list[tuple[dict, float]]:
        return [(claim, _keyword_score(query, self._claim_text(claim)))
                for claim in self._claims]

    def _get_evidence_summary(self, claim_id: str) -> str | None:
        """Get a concise evidence summary for a claim."""
        try:
            support = self._accessor.support(claim_id)
        except Exception:
            return None

        parts = []
        for obs in support.get("observations", [])[:2]:
            if isinstance(obs, dict) and "error" not in obs:
                prop = obs.get("measured_property",
                               obs.get("statement", ""))
                val = obs.get("value",
                              obs.get("measurement_value", ""))
                if prop:
                    parts.append(f"{prop}: {val}" if val else str(prop))

        for ev in support.get("evidence", [])[:2]:
            if isinstance(ev, dict) and "error" not in ev:
                desc = ev.get("description",
                              ev.get("artifact_path", ""))
                if desc:
                    parts.append(str(desc)[:100])

        return " | ".join(parts) if parts else None
