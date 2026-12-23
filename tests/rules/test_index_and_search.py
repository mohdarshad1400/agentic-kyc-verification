import pytest

from kyc_pipeline.documents.models import DocumentType
from kyc_pipeline.rules.embedder import AzureOpenAIEmbedder
from kyc_pipeline.rules.index import SEMANTIC_CONFIG, RulesIndexer, build_index
from kyc_pipeline.rules.models import ComplianceRule
from kyc_pipeline.rules.search import RuleSearch, build_filter
from tests.rules.fakes import FakeEmbedder, FakeIndexClient, FakeOpenAIClient, FakeSearchClient


def make_rule(rule_id: str) -> ComplianceRule:
    return ComplianceRule(
        rule_id=rule_id,
        title="Sample rule title",
        text="Sample rule text that is long enough.",
        applies_to=[DocumentType.ADDRESS_PROOF],
        source="test",
    )


def make_indexer(client: FakeSearchClient, batch_size: int = 500) -> RulesIndexer:
    return RulesIndexer(FakeIndexClient(), client, "kyc-rules", 3, batch_size=batch_size)


# --- index schema -----------------------------------------------------------


def test_index_schema():
    index = build_index("kyc-rules", 3072)
    fields = {f.name: f for f in index.fields}

    assert fields["rule_id"].key
    assert fields["rule_id"].filterable
    assert fields["applies_to"].filterable
    assert fields["text_vector"].vector_search_dimensions == 3072
    assert index.semantic_search.default_configuration_name == SEMANTIC_CONFIG


# --- indexer ----------------------------------------------------------------


def test_upload_sends_batches():
    client = FakeSearchClient()
    rules = [make_rule(f"KYC-ADR-00{i}") for i in range(1, 6)]

    count = make_indexer(client, batch_size=2).upload(rules, [[0.0] * 3] * 5)

    assert count == 5
    assert [len(batch) for batch in client.uploaded] == [2, 2, 1]


def test_upload_failure_names_the_rules():
    client = FakeSearchClient(fail_keys={"KYC-ADR-002"})
    rules = [make_rule("KYC-ADR-001"), make_rule("KYC-ADR-002")]

    with pytest.raises(RuntimeError, match="KYC-ADR-002"):
        make_indexer(client).upload(rules, [[0.0] * 3] * 2)


def test_upload_rejects_mismatched_vectors():
    with pytest.raises(ValueError, match="2 rules but 1 vectors"):
        make_indexer(FakeSearchClient()).upload(
            [make_rule("KYC-ADR-001"), make_rule("KYC-ADR-002")], [[0.0] * 3]
        )


def test_remove_stale_deletes_only_rules_not_in_file():
    client = FakeSearchClient(results=[{"rule_id": "KYC-ADR-001"}, {"rule_id": "KYC-OLD-001"}])

    removed = make_indexer(client).remove_stale({"KYC-ADR-001"})

    assert removed == ["KYC-OLD-001"]
    assert client.deleted == [{"rule_id": "KYC-OLD-001"}]


def test_remove_stale_does_nothing_when_index_matches_file():
    client = FakeSearchClient(results=[{"rule_id": "KYC-ADR-001"}])
    assert make_indexer(client).remove_stale({"KYC-ADR-001"}) == []
    assert client.deleted == []


# --- search -----------------------------------------------------------------


def test_build_filter():
    assert build_filter(None) is None
    assert build_filter(DocumentType.ADDRESS_PROOF) == "applies_to/any(t: t eq 'address_proof')"


def test_build_filter_can_exclude_rules():
    assert build_filter(DocumentType.ADDRESS_PROOF, frozenset({"KYC-ADR-001", "KYC-ADR-003"})) == (
        "applies_to/any(t: t eq 'address_proof') "
        "and not search.in(rule_id, 'KYC-ADR-001,KYC-ADR-003', ',')"
    )
    assert build_filter(None, frozenset({"KYC-ADR-001"})) == (
        "not search.in(rule_id, 'KYC-ADR-001', ',')"
    )


def test_search_runs_hybrid_query_with_semantic_ranker():
    client = FakeSearchClient(
        results=[
            {
                "rule_id": "KYC-ADR-001",
                "title": "Address proof must be recent",
                "text": "Dated within the last 3 months.",
                "source": "test",
                "@search.score": 0.03,
                "@search.reranker_score": 2.9,
            }
        ]
    )
    embedder = FakeEmbedder()

    hits = RuleSearch(client, embedder).search(
        "how old can a utility bill be", DocumentType.ADDRESS_PROOF, top=3
    )

    call = client.search_calls[0]
    assert call["search_text"] == "how old can a utility bill be"
    assert call["filter"] == "applies_to/any(t: t eq 'address_proof')"
    assert call["semantic_configuration_name"] == SEMANTIC_CONFIG
    assert call["top"] == 3
    vector_query = call["vector_queries"][0]
    assert vector_query.fields == "text_vector"
    assert vector_query.k_nearest_neighbors == 50
    assert embedder.calls == [["how old can a utility bill be"]]

    assert hits[0].rule_id == "KYC-ADR-001"
    assert hits[0].reranker_score == 2.9


def test_search_without_semantic_score():
    client = FakeSearchClient(
        results=[
            {
                "rule_id": "KYC-FRM-001",
                "title": "Form must be signed",
                "text": "Unsigned forms are returned.",
                "source": "test",
                "@search.score": 0.02,
            }
        ]
    )
    hits = RuleSearch(client, FakeEmbedder()).search("signature")
    assert hits[0].reranker_score is None
    assert client.search_calls[0]["filter"] is None


# --- embedder ---------------------------------------------------------------


def test_embedder_batches_and_keeps_order():
    client = FakeOpenAIClient()
    embedder = AzureOpenAIEmbedder(client, "text-embedding-3-large", 3072, batch_size=2)

    vectors = embedder.embed(["a", "bb", "ccc"])

    assert vectors == [[1.0], [2.0], [3.0]]
    assert [c["input"] for c in client.calls] == [["a", "bb"], ["ccc"]]
    assert client.calls[0]["dimensions"] == 3072
