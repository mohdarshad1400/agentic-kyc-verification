import json
from datetime import date
from pathlib import Path

import pytest

from kyc_pipeline.documents.models import DocumentType
from kyc_pipeline.validation.checks import (
    CODE_CHECKED_RULES,
    age_on,
    months_before,
    run_checks,
)
from kyc_pipeline.validation.models import Severity
from tests.agents.fakes import doc
from tests.validation.helpers import SUBMITTED, address, clean_case, form, identity

SAMPLE_RULES = Path(__file__).parents[2] / "sample_rules" / "kyc_rules.json"


def rule_ids(findings):
    return [(f.rule_id, f.severity) for f in findings]


def test_clean_case_has_no_findings():
    assert run_checks(clean_case(), SUBMITTED) == []


def test_every_code_checked_rule_exists_in_the_policy():
    policy_ids = {r["rule_id"] for r in json.loads(SAMPLE_RULES.read_text())}
    assert CODE_CHECKED_RULES.issubset(policy_ids)


# --- dates ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "months", "expected"),
    [
        (date(2026, 6, 15), 3, date(2026, 3, 15)),
        (date(2026, 5, 31), 3, date(2026, 2, 28)),
        (date(2026, 2, 10), 3, date(2025, 11, 10)),
    ],
)
def test_months_before(day, months, expected):
    assert months_before(day, months) == expected


def test_age_counts_birthday_not_yet_reached():
    assert age_on(date(2008, 6, 16), date(2026, 6, 15)) == 17
    assert age_on(date(2008, 6, 15), date(2026, 6, 15)) == 18


# --- case level ---------------------------------------------------------------


def test_missing_document_type_is_reported():
    findings = run_checks([identity(), form()], SUBMITTED)
    assert rule_ids(findings) == [("KYC-GEN-003", Severity.REVIEW)]
    assert "address_proof" in findings[0].message


def test_unknown_document_is_reported():
    unknown = doc("x-1", "random text")
    findings = run_checks([*clean_case(), unknown], SUBMITTED)
    assert rule_ids(findings) == [("KYC-GEN-003", Severity.REVIEW)]
    assert findings[0].doc_ids == ["x-1"]


# --- single documents ---------------------------------------------------------


def test_missing_fields_reported_once_with_field_names():
    findings = run_checks([identity(id_number=None), address(), form()], SUBMITTED)
    assert rule_ids(findings) == [("KYC-ID-001", Severity.REVIEW)]
    assert findings[0].message == "Missing or unreadable fields: id_number"


def test_low_ocr_confidence_goes_to_review():
    findings = run_checks([identity(confidence=0.55), address(), form()], SUBMITTED)
    assert rule_ids(findings) == [("KYC-GEN-002", Severity.REVIEW)]


def test_expired_identity_fails():
    findings = run_checks([identity(expiry_date="15/06/2026"), address(), form()], SUBMITTED)
    assert rule_ids(findings) == [("KYC-ID-002", Severity.FAIL)]


def test_wrong_pan_format_goes_to_review():
    case = [identity(id_number="TEST0001X"), address(), form(declared_id_number="TEST0001X")]
    assert rule_ids(run_checks(case, SUBMITTED)) == [("KYC-ID-003", Severity.REVIEW)]


def test_aadhaar_format():
    good = [identity(id_type="aadhaar", id_number="0000 1111 2222"), address()]
    bad = [identity(id_type="aadhaar", id_number="0000 1111"), address()]
    good_ids = [
        f.rule_id for f in run_checks([*good, form(declared_id_number="000011112222")], SUBMITTED)
    ]
    bad_ids = [
        f.rule_id for f in run_checks([*bad, form(declared_id_number="00001111")], SUBMITTED)
    ]
    assert "KYC-ID-004" not in good_ids
    assert "KYC-ID-004" in bad_ids


def test_under_18_fails():
    case = [identity(date_of_birth="16/06/2008"), address(), form(date_of_birth="16/06/2008")]
    assert rule_ids(run_checks(case, SUBMITTED)) == [("KYC-GEN-001", Severity.FAIL)]


def test_old_address_proof_fails():
    old = run_checks([identity(), address(document_date="14/03/2026"), form()], SUBMITTED)
    edge = run_checks([identity(), address(document_date="15/03/2026"), form()], SUBMITTED)
    assert rule_ids(old) == [("KYC-ADR-001", Severity.FAIL)]
    assert edge == []


@pytest.mark.parametrize(
    ("signature", "expected"), [(False, Severity.FAIL), (None, Severity.REVIEW)]
)
def test_form_signature(signature, expected):
    findings = run_checks([identity(), address(), form(signature_present=signature)], SUBMITTED)
    assert rule_ids(findings) == [("KYC-FRM-001", expected)]


# --- across documents ---------------------------------------------------------


def test_name_mismatch_between_identity_and_address():
    findings = run_checks([identity(), address(full_name="Other Person"), form()], SUBMITTED)
    assert rule_ids(findings) == [("KYC-ADR-003", Severity.REVIEW)]
    assert findings[0].doc_ids == ["id-1", "addr-1"]


def test_name_match_ignores_case_and_spacing():
    case = [identity(full_name="TEST  USER"), address(full_name="test user"), form()]
    assert run_checks(case, SUBMITTED) == []


def test_declared_id_and_date_of_birth_must_match():
    case = [
        identity(),
        address(),
        form(declared_id_number="TESTP0002X", date_of_birth="02/01/1990"),
    ]
    assert rule_ids(run_checks(case, SUBMITTED)) == [
        ("KYC-FRM-002", Severity.REVIEW),
        ("KYC-FRM-003", Severity.REVIEW),
    ]


def test_id_match_ignores_spaces_and_case():
    case = [identity(), address(), form(declared_id_number="testp 0001-x")]
    assert run_checks(case, SUBMITTED) == []


def test_missing_values_are_not_reported_twice():
    findings = run_checks([identity(full_name=None), address(), form()], SUBMITTED)
    assert rule_ids(findings) == [("KYC-ID-001", Severity.REVIEW)]


def test_messages_never_contain_values():
    case = [
        identity(id_number="TESTP0009Z", expiry_date="01/01/2020"),
        address(full_name="Other Person"),
        form(declared_id_number="TESTP0008Y"),
    ]
    text = " ".join(f.message for f in run_checks(case, SUBMITTED))
    for value in ("TESTP0009Z", "TESTP0008Y", "Other Person", "Test User", "2020"):
        assert value not in text


def test_case_with_only_unknown_documents():
    findings = run_checks([doc("x-1", "random")], SUBMITTED)
    assert {f.rule_id for f in findings} == {"KYC-GEN-003"}
    assert len(findings) == 4
    assert all(f.doc_ids in ([], ["x-1"]) for f in findings)


def test_doc_type_values_are_used_in_case_message():
    findings = run_checks([address(), form()], SUBMITTED)
    assert findings[0].message == f"Case has no {DocumentType.IDENTITY_PROOF.value}"
