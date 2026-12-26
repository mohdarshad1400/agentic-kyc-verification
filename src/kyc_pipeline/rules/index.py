"""The rules index in Azure AI Search: schema, upload, and removal of old rules."""

import logging
from typing import Any

from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    HnswParameters,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
    VectorSearch,
    VectorSearchAlgorithmMetric,
    VectorSearchProfile,
)

from kyc_pipeline.config import AzureSearchSettings
from kyc_pipeline.rules.models import ComplianceRule

logger = logging.getLogger(__name__)

VECTOR_PROFILE = "hnsw-profile"
HNSW_CONFIG = "hnsw-config"
SEMANTIC_CONFIG = "rules-semantic"


def build_index(name: str, embedding_dimensions: int) -> SearchIndex:
    fields = [
        # filterable, so a search can leave out rules that code already checks
        SimpleField(name="rule_id", type=SearchFieldDataType.String, key=True, filterable=True),
        SearchableField(name="title", type=SearchFieldDataType.String),
        SearchableField(name="text", type=SearchFieldDataType.String, analyzer_name="en.microsoft"),
        SimpleField(
            name="applies_to",
            type=SearchFieldDataType.Collection(SearchFieldDataType.String),
            filterable=True,
        ),
        SimpleField(
            name="category", type=SearchFieldDataType.String, filterable=True, facetable=True
        ),
        SimpleField(name="source", type=SearchFieldDataType.String),
        SearchField(
            name="text_vector",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=embedding_dimensions,
            vector_search_profile_name=VECTOR_PROFILE,
        ),
    ]
    vector_search = VectorSearch(
        algorithms=[
            HnswAlgorithmConfiguration(
                name=HNSW_CONFIG,
                parameters=HnswParameters(metric=VectorSearchAlgorithmMetric.COSINE),
            )
        ],
        profiles=[
            VectorSearchProfile(name=VECTOR_PROFILE, algorithm_configuration_name=HNSW_CONFIG)
        ],
    )
    semantic_search = SemanticSearch(
        default_configuration_name=SEMANTIC_CONFIG,
        configurations=[
            SemanticConfiguration(
                name=SEMANTIC_CONFIG,
                prioritized_fields=SemanticPrioritizedFields(
                    title_field=SemanticField(field_name="title"),
                    content_fields=[SemanticField(field_name="text")],
                ),
            )
        ],
    )
    return SearchIndex(
        name=name, fields=fields, vector_search=vector_search, semantic_search=semantic_search
    )


class RulesIndexer:
    def __init__(
        self,
        index_client: Any,
        search_client: Any,
        index_name: str,
        embedding_dimensions: int,
        batch_size: int = 500,
    ) -> None:
        self._index_client = index_client
        self._search_client = search_client
        self._index_name = index_name
        self._dimensions = embedding_dimensions
        self._batch_size = batch_size

    @classmethod
    def from_settings(
        cls, settings: AzureSearchSettings, embedding_dimensions: int
    ) -> "RulesIndexer":
        credential = AzureKeyCredential(settings.api_key.get_secret_value())
        return cls(
            SearchIndexClient(endpoint=settings.endpoint, credential=credential),
            SearchClient(
                endpoint=settings.endpoint,
                index_name=settings.rules_index_name,
                credential=credential,
            ),
            settings.rules_index_name,
            embedding_dimensions,
        )

    def ensure_index(self) -> None:
        self._index_client.create_or_update_index(build_index(self._index_name, self._dimensions))
        logger.info("rules index ready", extra={"extra_fields": {"index": self._index_name}})

    def upload(self, rules: list[ComplianceRule], vectors: list[list[float]]) -> int:
        if len(rules) != len(vectors):
            raise ValueError(f"{len(rules)} rules but {len(vectors)} vectors")
        docs = [rule.to_search_document(vec) for rule, vec in zip(rules, vectors, strict=True)]
        failed: list[str] = []
        for start in range(0, len(docs), self._batch_size):
            results = self._search_client.merge_or_upload_documents(
                documents=docs[start : start + self._batch_size]
            )
            failed += [r.key for r in results if not r.succeeded]
        if failed:
            raise RuntimeError(f"{len(failed)} rules failed to index: {', '.join(failed)}")
        return len(docs)

    def remove_stale(self, keep_ids: set[str]) -> list[str]:
        """Delete rules that are in the index but no longer in the file.

        Without this, a rule removed from the policy would still be found by search and
        the validation agent would keep applying it.
        """
        results = self._search_client.search(search_text="*", select=["rule_id"])
        stale = sorted(r["rule_id"] for r in results if r["rule_id"] not in keep_ids)
        if stale:
            self._search_client.delete_documents(documents=[{"rule_id": i} for i in stale])
            logger.info("removed old rules", extra={"extra_fields": {"rule_ids": stale}})
        return stale
