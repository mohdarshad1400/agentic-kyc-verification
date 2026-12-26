"""State shared by the agents.

A KYC case is a set of documents from one customer (for example an ID card, a utility
bill and the onboarding form). Agents work on the whole case, because the validation
step has to compare documents with each other.
"""

from datetime import date
from typing import Literal, TypedDict

from pydantic import BaseModel

from kyc_pipeline.agents.decisions import CaseStatus, ReviewDecision, RoutingDecision
from kyc_pipeline.documents.models import (
    AddressProof,
    DocumentType,
    IdentityProof,
    OCRResult,
    OnboardingForm,
)
from kyc_pipeline.validation.models import Finding

ExtractedFields = IdentityProof | AddressProof | OnboardingForm


class CaseDocument(BaseModel):
    doc_id: str
    ocr: OCRResult
    doc_type: DocumentType = DocumentType.UNKNOWN
    # Why the classifier chose this type, kept for audit and for human reviewers
    classification_reason: str = ""
    # Filled by the extraction agent; None until then, and for unknown documents
    fields: ExtractedFields | None = None
    # Field names that were dropped, with the reason. Never contains the values.
    extraction_issues: list[str] = []


class KYCState(TypedDict, total=False):
    case_id: str
    # Date the case was submitted. Age, expiry and "within 3 months" are measured from
    # this date, not from today, so re-running an old case gives the same result.
    submitted_on: date
    documents: list[CaseDocument]
    # Filled by the validation agent
    findings: list[Finding]
    # Filled by routing, the human reviewer (only for review cases) and the last step
    decision: RoutingDecision
    review: ReviewDecision
    final_status: CaseStatus
    decided_by: Literal["system", "reviewer"]
