"""Document types and the fields extracted from each one.

Every field is optional on purpose. The extraction agent fills what it can read, and
`missing_fields()` tells the validation and routing steps what is still missing.
A missing field is a reason to send a case to human review, not a crash.

Cleaning rules (dates, names, ID numbers) are written once as Annotated types and
reused in every schema.
"""

import re
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, ClassVar, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field

DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y")


class DocumentType(StrEnum):
    IDENTITY_PROOF = "identity_proof"
    ADDRESS_PROOF = "address_proof"
    ONBOARDING_FORM = "onboarding_form"
    UNKNOWN = "unknown"


def parse_date(value: object) -> object:
    """Accept the date formats seen on documents (31/12/1990, 31 Dec 1990, 1990-12-31).

    Day-first formats are tried before month-first because the documents are Indian.
    Anything that does not match is returned unchanged, so pydantic raises a clear error.
    """
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return text


def normalize_name(value: str | None) -> str | None:
    """Collapse extra spaces and use title case, so 'RAHUL  kumar' matches 'Rahul Kumar'."""
    if value is None:
        return None
    return " ".join(value.split()).title() or None


def normalize_id(value: str | None) -> str | None:
    """Remove spaces and dashes and use upper case: 'abcde 1234f' -> 'ABCDE1234F'."""
    if value is None:
        return None
    return re.sub(r"[\s-]", "", value).upper() or None


def normalize_postal_code(value: str | None) -> str | None:
    if value is None:
        return None
    return re.sub(r"\s", "", value) or None


FlexibleDate = Annotated[date | None, BeforeValidator(parse_date)]
PersonName = Annotated[str | None, AfterValidator(normalize_name)]
IdNumber = Annotated[str | None, AfterValidator(normalize_id)]
PostalCode = Annotated[str | None, AfterValidator(normalize_postal_code)]


def mask(value: str | None) -> str | None:
    """Show only the last four characters. Use this in logs; never log a full ID number."""
    if not value:
        return None
    return "*" * max(len(value) - 4, 0) + value[-4:]


class KYCFields(BaseModel):
    """Shared behaviour for all document schemas."""

    required_fields: ClassVar[tuple[str, ...]] = ()

    def missing_fields(self) -> list[str]:
        return [name for name in self.required_fields if getattr(self, name) in (None, "")]


class IdentityProof(KYCFields):
    required_fields: ClassVar[tuple[str, ...]] = ("full_name", "date_of_birth", "id_number")

    id_type: Literal["passport", "pan", "aadhaar", "voter_id", "driving_licence", "other"] = "other"
    full_name: PersonName = None
    date_of_birth: FlexibleDate = None
    id_number: IdNumber = None
    issue_date: FlexibleDate = None
    expiry_date: FlexibleDate = None

    @property
    def masked_id_number(self) -> str | None:
        return mask(self.id_number)


class AddressProof(KYCFields):
    required_fields: ClassVar[tuple[str, ...]] = ("full_name", "address_line", "postal_code")

    document_kind: Literal["utility_bill", "bank_statement", "rent_agreement", "other"] = "other"
    full_name: PersonName = None
    address_line: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: PostalCode = None
    document_date: FlexibleDate = None
    issuer: str | None = Field(default=None, description="Who issued it, e.g. the utility company")


class OnboardingForm(KYCFields):
    required_fields: ClassVar[tuple[str, ...]] = (
        "full_name",
        "date_of_birth",
        "address_line",
        "declared_id_number",
        "signature_present",
    )

    full_name: PersonName = None
    date_of_birth: FlexibleDate = None
    email: str | None = None
    phone: str | None = None
    address_line: str | None = None
    postal_code: PostalCode = None
    declared_id_number: IdNumber = Field(
        default=None, description="ID number the customer wrote on the form"
    )
    signature_present: bool | None = None

    @property
    def masked_declared_id_number(self) -> str | None:
        return mask(self.declared_id_number)


SCHEMAS: dict[DocumentType, type[KYCFields]] = {
    DocumentType.IDENTITY_PROOF: IdentityProof,
    DocumentType.ADDRESS_PROOF: AddressProof,
    DocumentType.ONBOARDING_FORM: OnboardingForm,
}


class OCRResult(BaseModel):
    """Text read from one document by Document Intelligence."""

    source_path: str
    text: str
    page_count: int = 0
    # Mean word confidence from OCR (0-1). Low values mean a blurry or bad scan.
    ocr_confidence: float | None = None
