"""Case decisions: what routing decides and what a human reviewer sends back."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class CaseStatus(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_REVIEW = "needs_review"


class RoutingDecision(BaseModel):
    status: CaseStatus
    # Rule IDs behind the decision, so a reviewer or auditor can see why
    rule_ids: list[str] = []
    explanation: str


class ReviewDecision(BaseModel):
    """What the reviewer sends back to resume a paused case."""

    reviewer: str = Field(min_length=1, max_length=100)
    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=500)
