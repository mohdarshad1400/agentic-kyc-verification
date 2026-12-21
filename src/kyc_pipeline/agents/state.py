"""State shared by the agents.

A KYC case is a set of documents from one customer (for example an ID card, a utility
bill and the onboarding form). Agents work on the whole case, because the validation
step has to compare documents with each other.
"""

from typing import TypedDict

from pydantic import BaseModel

from kyc_pipeline.documents.models import (
    AddressProof,
    DocumentType,
    IdentityProof,
    OCRResult,
    OnboardingForm,
)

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
    documents: list[CaseDocument]
