"""The case record: a small summary row per case, kept after the case is closed."""

from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from kyc_pipeline.validation.models import Finding


class CaseState(StrEnum):
    PROCESSING = "processing"
    NEEDS_REVIEW = "needs_review"
    # A reviewer's answer is being applied. Used as a lock so two reviewers cannot
    # decide the same case at the same time.
    REVIEWING = "reviewing"
    APPROVED = "approved"
    REJECTED = "rejected"
    FAILED = "failed"


CLOSED_STATES = {CaseState.APPROVED, CaseState.REJECTED}


class CaseRecord(BaseModel):
    """What is stored and shown about a case.

    No field values and no OCR text: findings only say what is wrong, never the
    values. The full case state lives in the LangGraph checkpoint while the case is
    open, and that checkpoint is deleted once the case is closed.
    """

    case_id: str
    status: CaseState
    submitted_on: date
    document_count: int
    decided_by: Literal["system", "reviewer"] | None = None
    reviewer: str | None = None
    review_note: str | None = None
    rule_ids: list[str] = []
    findings: list[Finding] = []
    created_at: datetime | None = None
    updated_at: datetime | None = None
