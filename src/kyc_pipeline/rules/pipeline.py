"""Ingest rules: file -> embeddings -> index, then remove rules no longer in the file."""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from kyc_pipeline.rules.loader import load_rules
from kyc_pipeline.rules.models import ComplianceRule

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class Indexer(Protocol):
    def ensure_index(self) -> None: ...
    def upload(self, rules: list[ComplianceRule], vectors: list[list[float]]) -> int: ...
    def remove_stale(self, keep_ids: set[str]) -> list[str]: ...


@dataclass
class IngestSummary:
    indexed: int
    removed: list[str] = field(default_factory=list)


def ingest_rules(path: Path, embedder: Embedder, indexer: Indexer) -> IngestSummary:
    # Load and validate first, so a broken file changes nothing in the index.
    rules = load_rules(path)
    vectors = embedder.embed([r.embedding_text() for r in rules])

    indexer.ensure_index()
    indexed = indexer.upload(rules, vectors)
    # Remove only after the upload worked, so a failed run never leaves the index empty.
    removed = indexer.remove_stale({r.rule_id for r in rules})

    logger.info(
        "rules ingested",
        extra={"extra_fields": {"file": str(path), "indexed": indexed, "removed": removed}},
    )
    return IngestSummary(indexed=indexed, removed=removed)
