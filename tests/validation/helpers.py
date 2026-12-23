"""Build synthetic cases for validation tests. All values are made up."""

from datetime import date

from kyc_pipeline.agents.state import CaseDocument
from kyc_pipeline.documents.models import (
    AddressProof,
    DocumentType,
    IdentityProof,
    OCRResult,
    OnboardingForm,
)

SUBMITTED = date(2026, 6, 15)


def _doc(doc_id: str, doc_type: DocumentType, fields, confidence: float | None = 0.98):
    return CaseDocument(
        doc_id=doc_id,
        ocr=OCRResult(source_path=f"{doc_id}.pdf", text="synthetic", ocr_confidence=confidence),
        doc_type=doc_type,
        fields=fields,
    )


def identity(**overrides) -> CaseDocument:
    values = {
        "id_type": "pan",
        "full_name": "Test User",
        "date_of_birth": "01/01/1990",
        "id_number": "TESTP0001X",
    }
    confidence = overrides.pop("confidence", 0.98)
    fields = IdentityProof(**(values | overrides))
    return _doc("id-1", DocumentType.IDENTITY_PROOF, fields, confidence)


def address(**overrides) -> CaseDocument:
    values = {
        "document_kind": "utility_bill",
        "full_name": "Test User",
        "address_line": "12 Sample Street",
        "postal_code": "110001",
        "document_date": "01/06/2026",
        "issuer": "Sample Power Ltd",
    }
    return _doc("addr-1", DocumentType.ADDRESS_PROOF, AddressProof(**(values | overrides)))


def form(**overrides) -> CaseDocument:
    values = {
        "full_name": "Test User",
        "date_of_birth": "01/01/1990",
        "address_line": "12 Sample Street",
        "declared_id_number": "TESTP0001X",
        "signature_present": True,
    }
    return _doc("form-1", DocumentType.ONBOARDING_FORM, OnboardingForm(**(values | overrides)))


def clean_case() -> list[CaseDocument]:
    return [identity(), address(), form()]
