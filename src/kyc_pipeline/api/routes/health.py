from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from kyc_pipeline import __version__
from kyc_pipeline.config import Settings, get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    version: str
    environment: str


@router.get("/health", response_model=HealthResponse)
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Liveness probe used by Docker and the container orchestrator."""
    return HealthResponse(status="ok", version=__version__, environment=settings.environment)
