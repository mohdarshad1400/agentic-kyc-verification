"""Deterministic checks: rules that code can decide exactly.

Dates, ages, ID formats and "does the name match" have a clear right answer, so code
checks them, not the model. The same case always gives the same findings, and every
finding points to a rule ID in the policy file.

Each check skips quietly when a value it needs is missing, because the missing value
is already reported by the completeness check. That avoids two findings for one gap.
"""

import calendar
import re
from collections.abc import Callable
from datetime import date

from kyc_pipeline.agents.state import CaseDocument
from kyc_pipeline.documents.models import (
    AddressProof,
    DocumentType,
    IdentityProof,
    OnboardingForm,
)
from kyc_pipeline.validation.models import Finding, Severity

# Starting value, not tuned: scans below this mean word confidence go to a person.
# It should be set from real scans and reviewer decisions.
MIN_OCR_CONFIDENCE = 0.80
ADDRESS_PROOF_MAX_AGE_MONTHS = 3
MIN_AGE_YEARS = 18

PAN_PATTERN = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
AADHAAR_PATTERN = re.compile(r"^\d{12}$")

COMPLETENESS_RULES = {
    DocumentType.IDENTITY_PROOF: "KYC-ID-001",
    DocumentType.ADDRESS_PROOF: "KYC-ADR-004",
    DocumentType.ONBOARDING_FORM: "KYC-FRM-004",
}

# Every rule a check below can report. The rest of the policy is reviewed by the model.
CODE_CHECKED_RULES = frozenset(
    {
        *COMPLETENESS_RULES.values(),
        "KYC-ID-002",
        "KYC-ID-003",
        "KYC-ID-004",
        "KYC-ADR-001",
        "KYC-ADR-003",
        "KYC-FRM-001",
        "KYC-FRM-002",
        "KYC-FRM-003",
        "KYC-GEN-001",
        "KYC-GEN-002",
        "KYC-GEN-003",
    }
)


def months_before(day: date, months: int) -> date:
    """Same day N months earlier; 31 May minus 3 months is 28/29 Feb."""
    month_index = day.year * 12 + day.month - 1 - months
    year, month = divmod(month_index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def age_on(born: date, on: date) -> int:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _first(documents: list[CaseDocument], doc_type: DocumentType) -> CaseDocument | None:
    return next((d for d in documents if d.doc_type == doc_type and d.fields), None)


def _differ(a: object, b: object) -> bool:
    """True only when both values are present and different; a missing value is not a mismatch."""
    return a is not None and b is not None and a != b


def _finding(rule_id: str, severity: Severity, message: str, *docs: CaseDocument) -> Finding:
    return Finding(
        rule_id=rule_id, severity=severity, message=message, doc_ids=[d.doc_id for d in docs]
    )


# --- case level --------------------------------------------------------------


def check_case_complete(documents: list[CaseDocument], submitted_on: date) -> list[Finding]:
    findings = [
        _finding("KYC-GEN-003", Severity.REVIEW, "Document type could not be identified", doc)
        for doc in documents
        if doc.doc_type == DocumentType.UNKNOWN
    ]
    present = {d.doc_type for d in documents}
    for doc_type in COMPLETENESS_RULES:
        if doc_type not in present:
            findings.append(
                _finding("KYC-GEN-003", Severity.REVIEW, f"Case has no {doc_type.value}")
            )
    return findings


# --- one document at a time ---------------------------------------------------


def check_required_fields(documents: list[CaseDocument], submitted_on: date) -> list[Finding]:
    findings = []
    for doc in documents:
        if doc.fields is None:
            continue
        missing = doc.fields.missing_fields()
        # An unknown signature is reported by the signature check, not here.
        missing = [f for f in missing if f != "signature_present"]
        if missing:
            findings.append(
                _finding(
                    COMPLETENESS_RULES[doc.doc_type],
                    Severity.REVIEW,
                    f"Missing or unreadable fields: {', '.join(missing)}",
                    doc,
                )
            )
    return findings


def check_scan_quality(documents: list[CaseDocument], submitted_on: date) -> list[Finding]:
    return [
        _finding("KYC-GEN-002", Severity.REVIEW, "Low OCR confidence; fields may be misread", doc)
        for doc in documents
        if doc.ocr.ocr_confidence is not None and doc.ocr.ocr_confidence < MIN_OCR_CONFIDENCE
    ]


def check_identity_documents(documents: list[CaseDocument], submitted_on: date) -> list[Finding]:
    findings = []
    for doc in documents:
        fields = doc.fields
        if not isinstance(fields, IdentityProof):
            continue
        if fields.expiry_date and fields.expiry_date <= submitted_on:
            findings.append(
                _finding("KYC-ID-002", Severity.FAIL, "Identity document has expired", doc)
            )
        if fields.id_number and fields.id_type == "pan" and not PAN_PATTERN.match(fields.id_number):
            findings.append(
                _finding("KYC-ID-003", Severity.REVIEW, "PAN number has the wrong format", doc)
            )
        if (
            fields.id_number
            and fields.id_type == "aadhaar"
            and not AADHAAR_PATTERN.match(fields.id_number)
        ):
            findings.append(
                _finding("KYC-ID-004", Severity.REVIEW, "Aadhaar number has the wrong format", doc)
            )
        if fields.date_of_birth and age_on(fields.date_of_birth, submitted_on) < MIN_AGE_YEARS:
            findings.append(
                _finding("KYC-GEN-001", Severity.FAIL, f"Customer is under {MIN_AGE_YEARS}", doc)
            )
    return findings


def check_address_proof_recent(documents: list[CaseDocument], submitted_on: date) -> list[Finding]:
    oldest_allowed = months_before(submitted_on, ADDRESS_PROOF_MAX_AGE_MONTHS)
    return [
        _finding(
            "KYC-ADR-001",
            Severity.FAIL,
            f"Address proof is older than {ADDRESS_PROOF_MAX_AGE_MONTHS} months",
            doc,
        )
        for doc in documents
        if isinstance(doc.fields, AddressProof)
        and doc.fields.document_date
        and doc.fields.document_date < oldest_allowed
    ]


def check_form_signed(documents: list[CaseDocument], submitted_on: date) -> list[Finding]:
    findings = []
    for doc in documents:
        if not isinstance(doc.fields, OnboardingForm):
            continue
        if doc.fields.signature_present is False:
            findings.append(_finding("KYC-FRM-001", Severity.FAIL, "Form is not signed", doc))
        elif doc.fields.signature_present is None:
            findings.append(
                _finding("KYC-FRM-001", Severity.REVIEW, "Could not tell if form is signed", doc)
            )
    return findings


# --- across documents --------------------------------------------------------


def check_documents_match(documents: list[CaseDocument], submitted_on: date) -> list[Finding]:
    """Compare the identity proof with the address proof and the form.

    Values were cleaned by the schemas (title-case names, ID without spaces, real dates),
    so a plain comparison works. Any difference goes to a person, because it may be an
    OCR error and not fraud.
    """
    identity = _first(documents, DocumentType.IDENTITY_PROOF)
    if identity is None:
        return []
    id_fields = identity.fields
    findings = []

    address = _first(documents, DocumentType.ADDRESS_PROOF)
    if address and _differ(id_fields.full_name, address.fields.full_name):
        findings.append(
            _finding(
                "KYC-ADR-003",
                Severity.REVIEW,
                "Name on address proof does not match identity proof",
                identity,
                address,
            )
        )

    form = _first(documents, DocumentType.ONBOARDING_FORM)
    if form is None:
        return findings
    if _differ(id_fields.id_number, form.fields.declared_id_number):
        findings.append(
            _finding(
                "KYC-FRM-002",
                Severity.REVIEW,
                "ID number on form does not match identity proof",
                identity,
                form,
            )
        )
    if _differ(id_fields.date_of_birth, form.fields.date_of_birth):
        findings.append(
            _finding(
                "KYC-FRM-003",
                Severity.REVIEW,
                "Date of birth on form does not match identity proof",
                identity,
                form,
            )
        )
    return findings


CHECKS: list[Callable[[list[CaseDocument], date], list[Finding]]] = [
    check_case_complete,
    check_required_fields,
    check_scan_quality,
    check_identity_documents,
    check_address_proof_recent,
    check_form_signed,
    check_documents_match,
]


def run_checks(documents: list[CaseDocument], submitted_on: date) -> list[Finding]:
    findings: list[Finding] = []
    for check in CHECKS:
        findings.extend(check(documents, submitted_on))
    return findings
