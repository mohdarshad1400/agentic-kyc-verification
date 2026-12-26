import json
from datetime import date

import pytest

from kyc_pipeline.documents.models import DocumentType
from kyc_pipeline.mcp_server import build_server
from kyc_pipeline.rules.models import RuleHit
from tests.cases.helpers import make_service, ocr


class StubRuleSearch:
    def __init__(self):
        self.calls = []

    def search(self, query, doc_type=None, top=5, exclude_ids=frozenset()):
        self.calls.append({"query": query, "doc_type": doc_type, "top": top})
        return [
            RuleHit(
                rule_id="KYC-ADR-001",
                title="Address proof must be recent",
                text="Dated within the last 3 months.",
                source="Sample KYC policy",
                score=0.03,
            )
        ]


@pytest.fixture
def setup():
    service = make_service()
    rules = StubRuleSearch()
    return build_server(service, rules), service, rules


async def call(server, name, args):
    """Tool output as Python data. Lists come back in structured_content["result"]."""
    result = await server.call_tool(name, args)
    if result.structured_content and "result" in result.structured_content:
        return result.structured_content["result"]
    return json.loads(result.content[0].text)


async def test_only_read_only_tools_are_exposed(setup):
    server, _, _ = setup
    tools = await server.list_tools()

    assert sorted(t.name for t in tools) == ["get_case", "list_review_queue", "search_kyc_rules"]
    assert all(t.annotations.read_only_hint for t in tools)
    assert not any("approve" in t.name or "review_case" in t.name for t in tools)


async def test_get_case_and_queue(setup):
    server, service, _ = setup
    service.start_case("case-1", [ocr("NEEDS-REVIEW")], date(2026, 6, 15))

    case = await call(server, "get_case", {"case_id": "case-1"})
    assert case["status"] == "needs_review"
    assert case["findings"][0]["rule_id"] == "KYC-ADR-003"

    queue = await call(server, "list_review_queue", {})
    assert queue == [
        {"case_id": "case-1", "submitted_on": "2026-06-15", "rule_ids": ["KYC-ADR-003"]}
    ]

    missing = await call(server, "get_case", {"case_id": "nope"})
    assert "not found" in missing["error"]


async def test_rule_search_tool(setup):
    server, _, rules = setup
    hits = await call(
        server,
        "search_kyc_rules",
        {"query": "how old can a bill be", "document_type": "address_proof", "top": 50},
    )

    assert hits[0]["rule_id"] == "KYC-ADR-001"
    assert rules.calls == [
        {"query": "how old can a bill be", "doc_type": DocumentType.ADDRESS_PROOF, "top": 10}
    ]
