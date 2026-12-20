"""State shared by the agents.

A KYC case is a set of documents from one customer (for example an ID card, a utility
bill and the onboarding form). Agents work on the whole case, because the validation
step has to compare documents with each other.
"""

from typing import TypedDict

from pydantic import BaseModel

from kyc_pipeline.documents.models import DocumentType, OCRResult


class CaseDocument(BaseModel):
    doc_id: str
    ocr: OCRResult
    doc_type: DocumentType = DocumentType.UNKNOWN
    # Why the classifier chose this type, kept for audit and for human reviewers
    classification_reason: str = ""


class KYCState(TypedDict, total=False):
    case_id: str
    documents: list[CaseDocument]
