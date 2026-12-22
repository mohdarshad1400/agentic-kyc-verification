import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from kyc_pipeline.documents.models import DocumentType
from kyc_pipeline.rules.loader import RuleFileError, load_rules
from kyc_pipeline.rules.models import ComplianceRule

SAMPLE_FILE = Path(__file__).parents[2] / "sample_rules" / "kyc_rules.json"


def rule(**overrides) -> dict:
    data = {
        "rule_id": "KYC-ADR-001",
        "title": "Address proof must be recent",
        "text": "An address proof must be dated within the last 3 months.",
        "applies_to": ["address_proof"],
        "source": "test",
    }
    return data | overrides


def test_sample_rules_file_is_valid():
    rules = load_rules(SAMPLE_FILE)
    assert len(rules) >= 10
    assert all(r.applies_to for r in rules)


def test_every_document_type_has_rules():
    rules = load_rules(SAMPLE_FILE)
    covered = {t for r in rules for t in r.applies_to}
    assert covered == {
        DocumentType.IDENTITY_PROOF,
        DocumentType.ADDRESS_PROOF,
        DocumentType.ONBOARDING_FORM,
    }


@pytest.mark.parametrize(
    "overrides",
    [
        {"rule_id": "adr-1"},
        {"applies_to": []},
        {"applies_to": ["unknown"]},
        {"applies_to": ["passport"]},
        {"text": "short"},
    ],
)
def test_invalid_rules_are_rejected(overrides):
    with pytest.raises(ValidationError):
        ComplianceRule(**rule(**overrides))


def test_search_document_has_index_fields():
    doc = ComplianceRule(**rule()).to_search_document([0.1, 0.2])
    assert doc["rule_id"] == "KYC-ADR-001"
    assert doc["applies_to"] == ["address_proof"]
    assert doc["text_vector"] == [0.1, 0.2]


def test_embedding_text_includes_title():
    r = ComplianceRule(**rule())
    assert r.embedding_text().startswith("Address proof must be recent\n")


def test_duplicate_ids_are_rejected(tmp_path):
    path = tmp_path / "rules.json"
    path.write_text(json.dumps([rule(), rule(title="Another title")]))
    with pytest.raises(RuleFileError, match="KYC-ADR-001"):
        load_rules(path)


def test_broken_json_gives_clear_error(tmp_path):
    path = tmp_path / "rules.json"
    path.write_text("[{not json")
    with pytest.raises(RuleFileError, match="cannot read"):
        load_rules(path)


def test_invalid_rule_in_file_gives_clear_error(tmp_path):
    path = tmp_path / "rules.json"
    path.write_text(json.dumps([rule(applies_to=[])]))
    with pytest.raises(RuleFileError, match="invalid rules"):
        load_rules(path)


def test_missing_file_gives_clear_error(tmp_path):
    with pytest.raises(RuleFileError, match="cannot read"):
        load_rules(tmp_path / "missing.json")
