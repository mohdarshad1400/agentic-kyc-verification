"""FastAPI dependencies. Tests replace these with in-memory versions via
app.dependency_overrides, so they need no Azure or Postgres."""

from functools import lru_cache

from kyc_pipeline.cases.service import CaseService
from kyc_pipeline.config import get_settings


@lru_cache
def get_case_service() -> CaseService:
    # Built on first use, not at import, so the app can start (and /health can
    # answer) even before Azure and Postgres are reachable.
    from kyc_pipeline.cases.factory import build_case_service

    return build_case_service(get_settings())
