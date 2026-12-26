"""All values here are made up. Never use real identity numbers in tests."""

from datetime import date

import pytest
from pydantic import ValidationError

from kyc_pipeline.documents.models import (
    SCHEMAS,
    AddressProof,
    DocumentType,
    IdentityProof,
    OnboardingForm,
    mask,
    parse_date,
)


@pytest.mark.parametrize(
    "text",
    ["1990-03-12", "12/03/1990", "12-03-1990", "12.03.1990", "12 Mar 1990", "12 March 1990"],
)
def test_parse_date_accepts_document_formats(text):
    assert parse_date(text) == date(1990, 3, 12)


def test_parse_date_is_day_first():
    # 04/05/1990 is 4 May on Indian documents, not April 5
    assert parse_date("04/05/1990") == date(1990, 5, 4)


def test_blank_date_becomes_none():
    assert IdentityProof(date_of_birth="  ").date_of_birth is None


def test_unreadable_date_is_rejected():
    with pytest.raises(ValidationError):
        IdentityProof(date_of_birth="sometime in 1990")


def test_name_is_cleaned():
    assert IdentityProof(full_name="  RAHUL   kumar ").full_name == "Rahul Kumar"


def test_id_number_is_normalized():
    assert IdentityProof(id_number="abcde 1234-f").id_number == "ABCDE1234F"


def test_postal_code_spaces_removed():
    assert AddressProof(postal_code="110 001").postal_code == "110001"


def test_masked_id_shows_last_four_only():
    doc = IdentityProof(id_number="XYZ9876543")
    assert doc.masked_id_number == "******6543"
    assert mask("12") == "12"
    assert mask(None) is None


def test_missing_fields_lists_required_gaps():
    doc = IdentityProof(full_name="Test User")
    assert doc.missing_fields() == ["date_of_birth", "id_number"]


def test_complete_document_has_no_missing_fields():
    doc = AddressProof(full_name="Test User", address_line="12 Sample Street", postal_code="110001")
    assert doc.missing_fields() == []


def test_signature_false_is_not_missing_but_none_is():
    base = dict(
        full_name="Test User",
        date_of_birth="01/01/1990",
        address_line="12 Sample Street",
        declared_id_number="TEST0001",
    )
    assert OnboardingForm(**base, signature_present=False).missing_fields() == []
    assert OnboardingForm(**base).missing_fields() == ["signature_present"]


def test_every_known_type_has_a_schema():
    assert set(SCHEMAS) == {t for t in DocumentType if t != DocumentType.UNKNOWN}


def test_unknown_id_type_is_rejected():
    with pytest.raises(ValidationError):
        IdentityProof(id_type="library_card")
