"""Build the real service against Postgres with dummy Azure settings. No Azure call is
made: the clients are only constructed. This catches wiring mistakes (wrong argument
order, missing setup) that tests with in-memory parts cannot see."""

import pytest

from kyc_pipeline.cases.factory import build_case_service
from kyc_pipeline.config import Settings
from tests.cases.helpers import TEST_DATABASE_URL


@pytest.fixture
def settings(monkeypatch):
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    for name, value in {
        "DATABASE_URL": TEST_DATABASE_URL,
        "AZURE_OPENAI__ENDPOINT": "https://example.openai.azure.com",
        "AZURE_OPENAI__API_KEY": "dummy",
        "AZURE_SEARCH__ENDPOINT": "https://example.search.windows.net",
        "AZURE_SEARCH__API_KEY": "dummy",
        "DOC_INTELLIGENCE__ENDPOINT": "https://example.cognitiveservices.azure.com",
        "DOC_INTELLIGENCE__API_KEY": "dummy",
    }.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)


def test_real_service_builds_and_creates_tables(settings):
    service = build_case_service(settings)
    try:
        assert isinstance(service.review_queue(), list)  # table exists and can be read
        nodes = set(service._graph.get_graph().nodes)
        assert {"classify", "extract", "validate", "route", "human_review", "finalize"} <= nodes
    finally:
        service.close()
