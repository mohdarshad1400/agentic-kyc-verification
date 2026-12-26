"""Embeddings with Azure OpenAI."""

import logging
from typing import Any

from openai import AzureOpenAI

from kyc_pipeline.config import AzureOpenAISettings

logger = logging.getLogger(__name__)


class AzureOpenAIEmbedder:
    def __init__(self, client: Any, deployment: str, dimensions: int, batch_size: int = 64):
        self._client = client
        self._deployment = deployment
        self._dimensions = dimensions
        self._batch_size = batch_size

    @classmethod
    def from_settings(cls, settings: AzureOpenAISettings) -> "AzureOpenAIEmbedder":
        # The OpenAI client retries 429s and 5xx errors with backoff on its own.
        client = AzureOpenAI(
            azure_endpoint=settings.endpoint,
            api_key=settings.api_key.get_secret_value(),
            api_version=settings.api_version,
            max_retries=5,
        )
        return cls(client, settings.embedding_deployment, settings.embedding_dimensions)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            response = self._client.embeddings.create(
                model=self._deployment,
                input=texts[start : start + self._batch_size],
                dimensions=self._dimensions,
            )
            # Each item carries its index; sort so vectors line up with the input texts.
            vectors.extend(item.embedding for item in sorted(response.data, key=lambda d: d.index))
        logger.info("embedded texts", extra={"extra_fields": {"count": len(texts)}})
        return vectors
