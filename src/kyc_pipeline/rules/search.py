"""Hybrid search over the rules index.

One request runs keyword (BM25) and vector search together. Azure merges the two lists
with Reciprocal Rank Fusion (RRF), and the semantic ranker re-scores the top results.

Why both: a query like "PAN format" needs the exact word PAN (keyword search is good at
that), while "how old can a utility bill be" should find a rule that says "dated within
the last 3 months" without sharing many words (vector search is good at that).
"""

import logging
from typing import Any, Protocol

from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from azure.search.documents.models import QueryType, VectorizedQuery

from kyc_pipeline.config import AzureSearchSettings
from kyc_pipeline.documents.models import DocumentType
from kyc_pipeline.rules.index import SEMANTIC_CONFIG
from kyc_pipeline.rules.models import RuleHit

logger = logging.getLogger(__name__)

# The semantic ranker re-scores up to 50 results, so we give it 50 vector candidates.
VECTOR_CANDIDATES = 50


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


def build_filter(
    doc_type: DocumentType | None, exclude_ids: frozenset[str] = frozenset()
) -> str | None:
    """Only rules for this document type, minus the excluded rule IDs.

    DocumentType values and rule IDs (checked by a pattern) contain no quotes or
    commas, so they are safe to put in the filter as they are.
    """
    parts = []
    if doc_type is not None:
        parts.append(f"applies_to/any(t: t eq '{doc_type.value}')")
    if exclude_ids:
        parts.append(f"not search.in(rule_id, '{','.join(sorted(exclude_ids))}', ',')")
    return " and ".join(parts) or None


class RuleSearch:
    def __init__(self, client: Any, embedder: Embedder) -> None:
        self._client = client
        self._embedder = embedder

    @classmethod
    def from_settings(cls, settings: AzureSearchSettings, embedder: Embedder) -> "RuleSearch":
        client = SearchClient(
            endpoint=settings.endpoint,
            index_name=settings.rules_index_name,
            credential=AzureKeyCredential(settings.api_key.get_secret_value()),
        )
        return cls(client, embedder)

    def search(
        self,
        query: str,
        doc_type: DocumentType | None = None,
        top: int = 5,
        exclude_ids: frozenset[str] = frozenset(),
    ) -> list[RuleHit]:
        vector = self._embedder.embed([query])[0]
        results = self._client.search(
            search_text=query,
            vector_queries=[
                VectorizedQuery(
                    vector=vector,
                    k_nearest_neighbors=max(VECTOR_CANDIDATES, top),
                    fields="text_vector",
                )
            ],
            filter=build_filter(doc_type, exclude_ids),
            query_type=QueryType.SEMANTIC,
            semantic_configuration_name=SEMANTIC_CONFIG,
            top=top,
            select=["rule_id", "title", "text", "source"],
        )
        hits = [
            RuleHit(
                rule_id=r["rule_id"],
                title=r["title"],
                text=r["text"],
                source=r["source"],
                score=r["@search.score"],
                reranker_score=r.get("@search.reranker_score"),
            )
            for r in results
        ]
        logger.info(
            "rule search done",
            extra={
                "extra_fields": {
                    "doc_type": doc_type.value if doc_type else None,
                    "rule_ids": [h.rule_id for h in hits],
                }
            },
        )
        return hits
