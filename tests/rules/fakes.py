"""Fakes for the Azure clients, so tests run without Azure."""

from dataclasses import dataclass
from types import SimpleNamespace


@dataclass
class IndexingResult:
    key: str
    succeeded: bool = True


class FakeSearchClient:
    def __init__(self, results: list[dict] | None = None, fail_keys: set[str] = frozenset()):
        self.results = results or []
        self.fail_keys = fail_keys
        self.search_calls: list[dict] = []
        self.uploaded: list[list[dict]] = []
        self.deleted: list[dict] = []

    def search(self, **kwargs):
        self.search_calls.append(kwargs)
        return iter(self.results)

    def merge_or_upload_documents(self, documents):
        self.uploaded.append(documents)
        return [IndexingResult(d["rule_id"], d["rule_id"] not in self.fail_keys) for d in documents]

    def delete_documents(self, documents):
        self.deleted.extend(documents)


class FakeIndexClient:
    def __init__(self):
        self.indexes = []

    def create_or_update_index(self, index):
        self.indexes.append(index)


class FakeEmbedder:
    """Returns a fixed-size vector per text and records what it was asked to embed."""

    def __init__(self, dimensions: int = 3):
        self.dimensions = dimensions
        self.calls: list[list[str]] = []

    def embed(self, texts):
        self.calls.append(texts)
        return [[float(i)] * self.dimensions for i in range(len(texts))]


class FakeOpenAIClient:
    """Mimics client.embeddings.create; returns items out of order to test sorting."""

    def __init__(self):
        self.calls: list[dict] = []
        self.embeddings = SimpleNamespace(create=self._create)

    def _create(self, model, input, dimensions):
        self.calls.append({"model": model, "input": input, "dimensions": dimensions})
        items = [
            SimpleNamespace(index=i, embedding=[float(len(text))]) for i, text in enumerate(input)
        ]
        return SimpleNamespace(data=list(reversed(items)))
