"""Optional consultation module for uncertainty-triggered knowledge retrieval.

Provides semantic search over LC knowledge claims, accessed through the
MCP adapter as lc_consult and lc_what_do_we_know.

Retrieval backends:
  - keyword (default): no dependencies, no network activity
  - embedding: requires learning-contract[consult], explicit opt-in

Does not certify applicability. Similarity is a retrieval signal,
not evidence that a finding transfers to the current context.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .access import StoreAccessor


def _keyword_score(query: str, text: str) -> float:
    """Simple keyword overlap score (default backend)."""
    query_words = set(re.findall(r'\w{3,}', query.lower()))
    text_words = set(re.findall(r'\w{3,}', text.lower()))
    if not query_words:
        return 0.0
    return len(query_words & text_words) / len(query_words)


class ConsultationIndex:
    """In-memory index for uncertainty-triggered knowledge consultation.

    Builds over non-superseded knowledge claims from a StoreAccessor.

    Backend selection:
      - ``embedding_model=None`` (default): keyword matching, no network
        activity, no additional dependencies.
      - ``embedding_model="all-MiniLM-L6-v2"`` (or any sentence-transformers
        model): embedding similarity. Requires ``learning-contract[consult]``.
        The model is loaded with ``local_files_only=True`` — nothing is
        downloaded implicitly. Pre-download the model (or pass a local
        path); if it is not available locally the index falls back to
        keyword matching with a diagnostic in ``backend``. No
        organizational knowledge is transmitted.

    The index is built once at construction. Call ``rebuild()`` after
    adding new claims to the underlying stores.
    """

    def __init__(self, accessor: "StoreAccessor",
                 embedding_model: str | None = None):
        self._accessor = accessor
        self._embedding_model_name = embedding_model
        self._claims: list[dict] = []
        self._embeddings = None
        self._model = None
        self._embedding_available = False
        self._backend_note: str = ""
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

        if self._embedding_model_name is not None:
            try:
                self._build_embeddings()
                self._embedding_available = True
                self._backend_note = ""
            except ImportError as e:
                self._embedding_available = False
                self._backend_note = (
                    f"sentence-transformers not available: {e}. "
                    "Install learning-contract[consult] for embedding retrieval.")
            except Exception as e:
                self._embedding_available = False
                self._backend_note = f"embedding initialization failed: {e}"

    def _build_embeddings(self):
        """Build embedding vectors. Called only when explicitly requested.

        The model is loaded with ``local_files_only=True``: no implicit
        downloads. If the model is not in the local cache, loading fails
        and the index falls back to keyword matching with a note explaining
        how to make the model available.
        """
        from sentence_transformers import SentenceTransformer
        import numpy as np

        if self._model is None:
            try:
                self._model = SentenceTransformer(
                    self._embedding_model_name, local_files_only=True)
            except Exception as e:
                raise RuntimeError(
                    f"embedding model '{self._embedding_model_name}' is not "
                    "available locally and learning-contract never downloads "
                    "models implicitly. Pre-download it (e.g. python -c "
                    "\"from sentence_transformers import SentenceTransformer; "
                    f"SentenceTransformer('{self._embedding_model_name}')\" ) "
                    "or point embedding_model at a local model path."
                ) from e

        texts = [self._claim_text(c) for c in self._claims]
        self._embeddings = self._model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False)

    def _claim_text(self, claim: dict) -> str:
        """Build the searchable text for a claim."""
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
        """Active retrieval backend with initialization status."""
        if self._embedding_available:
            return "embedding"
        if self._backend_note:
            return f"keyword ({self._backend_note})"
        return "keyword"

    @property
    def backend_type(self) -> str:
        """Simple backend type without diagnostics."""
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
            List of candidate findings. Each contains:
              - claim: identity, statement, version, evidence refs
              - score: retrieval score (NOT applicability)
              - backend: active retrieval method
              - evidence: structured resolution detail
              - limitations: scope, exclusions, applicability

            Empty list if nothing exceeds the threshold.
        """
        if not self._claims:
            return []

        scored = self._score_claims(uncertainty)
        scored.sort(key=lambda x: x[1], reverse=True)

        results = []
        for claim, score in scored[:top_k * 2]:
            if score < min_score:
                continue
            if len(results) >= top_k:
                break

            claim_id = claim.get("id", claim.get("record_id", ""))
            source_refs = claim.get("source_evidence_refs", [])
            evidence_detail = self._get_evidence_detail(claim_id, source_refs)

            results.append({
                "claim": {
                    "id": claim_id,
                    "statement": claim.get("statement", ""),
                    "category": claim.get("category", ""),
                    "version": claim.get("version", ""),
                    "adjudication_status": claim.get(
                        "adjudication_status", ""),
                    "source_evidence_refs": source_refs,
                },
                "score": round(score, 4),
                "backend": self.backend_type,
                "evidence": evidence_detail,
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

    def _get_evidence_detail(self, claim_id: str,
                              source_refs: list) -> dict:
        """Get structured evidence detail for a claim.

        Returns resolved evidence summaries AND unresolved references
        so the consumer knows what could and couldn't be traced.
        """
        result = {
            "summary": None,
            "source_refs": list(source_refs),
            "resolved_count": 0,
            "unresolved": [],
        }

        try:
            support = self._accessor.support(claim_id)
        except KeyError:
            # Claim not found in support traversal
            return result
        except Exception:
            # ConflictError or other access issue
            result["unresolved"].append({
                "id": claim_id, "error": "support_traversal_failed"})
            return result

        parts = []
        resolved = 0

        # Check observations
        for obs in support.get("observations", []):
            if isinstance(obs, dict):
                if "error" in obs:
                    result["unresolved"].append({
                        "id": obs.get("id", "unknown"),
                        "error": obs["error"],
                    })
                else:
                    resolved += 1
                    prop = obs.get("measured_property",
                                   obs.get("statement", ""))
                    val = obs.get("value",
                                  obs.get("measurement_value", ""))
                    if prop:
                        parts.append(f"{prop}: {val}" if val else str(prop))

        # Check evidence artifacts
        for ev in support.get("evidence", []):
            if isinstance(ev, dict):
                if "error" in ev:
                    result["unresolved"].append({
                        "id": ev.get("id", "unknown"),
                        "error": ev["error"],
                    })
                else:
                    resolved += 1
                    desc = ev.get("description",
                                  ev.get("artifact_path", ""))
                    if desc:
                        parts.append(str(desc)[:100])

        # Check interventions
        for iv in support.get("interventions", []):
            if isinstance(iv, dict):
                if "error" in iv:
                    result["unresolved"].append({
                        "id": iv.get("id", "unknown"),
                        "error": iv["error"],
                    })
                else:
                    resolved += 1

        result["summary"] = " | ".join(parts) if parts else None
        result["resolved_count"] = resolved
        return result
