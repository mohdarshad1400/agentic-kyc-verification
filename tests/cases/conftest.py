import os
import uuid

import pytest

from kyc_pipeline.cases.store import MemoryCaseStore, PostgresCaseStore, open_pool

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture
def pg_pool():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    pool = open_pool(TEST_DATABASE_URL, max_size=4)
    store = PostgresCaseStore(pool)
    store.setup()
    with pool.connection() as conn:
        conn.execute("TRUNCATE kyc_cases")
    yield pool
    pool.close()


@pytest.fixture(params=["memory", "postgres"])
def store(request):
    if request.param == "memory":
        return MemoryCaseStore()
    return PostgresCaseStore(request.getfixturevalue("pg_pool"))


@pytest.fixture
def case_id() -> str:
    return f"case-{uuid.uuid4().hex[:12]}"
