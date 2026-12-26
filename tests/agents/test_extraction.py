from datetime import date

from kyc_pipeline.agents.extraction import (
    ExtractedField,
    ExtractionAgent,
    ExtractionOutput,
    describe_fields,
    value_in_text,
)
from kyc_pipeline.documents.models import DocumentType, IdentityProof
from tests.agents.mocks import FORM_TEXT, ID_CARD_TEXT, UTILITY_BILL_TEXT, SequenceLLM, doc


def out(**pairs: str) -> ExtractionOutput:
    return ExtractionOutput(fields=[ExtractedField(name=k, value=v) for k, v in pairs.items()])


def typed(doc_id: str, text: str, doc_type: DocumentType):
    return doc(doc_id, text).model_copy(update={"doc_type": doc_type})


def test_extracts_and_cleans_identity_fields():
    llm = SequenceLLM(
        out(
            id_type="pan", full_name="TEST USER", date_of_birth="01/01/1990", id_number="TESTP0001X"
        )
    )
    result = ExtractionAgent(llm).extract(typed("d1", ID_CARD_TEXT, DocumentType.IDENTITY_PROOF))

    assert isinstance(result.fields, IdentityProof)
    assert result.fields.full_name == "Test User"
    assert result.fields.date_of_birth == date(1990, 1, 1)
    assert result.fields.id_number == "TESTP0001X"
    assert result.fields.id_type == "pan"
    assert result.fields.missing_fields() == []
    assert result.extraction_issues == []


def test_made_up_value_is_dropped_and_reported():
    llm = SequenceLLM(out(full_name="TEST USER", id_number="ZZZZZ9999Z"))
    result = ExtractionAgent(llm).extract(typed("d1", ID_CARD_TEXT, DocumentType.IDENTITY_PROOF))

    assert result.fields.id_number is None
    assert "id_number" in result.fields.missing_fields()
    assert result.extraction_issues == ["id_number: value not found in the document text"]


def test_issues_never_contain_the_value():
    llm = SequenceLLM(out(id_number="ZZZZZ9999Z", date_of_birth="TEST USER"))
    result = ExtractionAgent(llm).extract(typed("d1", ID_CARD_TEXT, DocumentType.IDENTITY_PROOF))

    joined = " ".join(result.extraction_issues)
    assert "ZZZZZ9999Z" not in joined
    assert "TEST USER" not in joined


def test_bad_date_drops_only_that_field():
    text = "Passport\nName: TEST USER\nDate of Birth: 1st Jan 1990\nNo: T0000001"
    llm = SequenceLLM(
        out(full_name="TEST USER", date_of_birth="1st Jan 1990", id_number="T0000001")
    )
    result = ExtractionAgent(llm).extract(typed("d1", text, DocumentType.IDENTITY_PROOF))

    assert result.fields.full_name == "Test User"
    assert result.fields.id_number == "T0000001"
    assert result.fields.date_of_birth is None
    assert result.extraction_issues == [
        "date_of_birth: value could not be read in the expected format"
    ]


def test_judgement_fields_are_checked_against_allowed_values():
    llm = SequenceLLM(out(signature_present="true", full_name="Test User"))
    result = ExtractionAgent(llm).extract(typed("d1", FORM_TEXT, DocumentType.ONBOARDING_FORM))
    assert result.fields.signature_present is True

    llm = SequenceLLM(out(id_type="ration_card"))
    result = ExtractionAgent(llm).extract(typed("d1", ID_CARD_TEXT, DocumentType.IDENTITY_PROOF))
    assert result.fields.id_type == "other"
    assert result.extraction_issues == ["id_type: value could not be read in the expected format"]


def test_unknown_field_names_and_repeats_are_ignored():
    llm = SequenceLLM(
        ExtractionOutput(
            fields=[
                ExtractedField(name="full_name", value="Test User"),
                ExtractedField(name="full_name", value="Sample Power Ltd"),
                ExtractedField(name="favourite_colour", value="Electricity"),
            ]
        )
    )
    result = ExtractionAgent(llm).extract(
        typed("d1", UTILITY_BILL_TEXT, DocumentType.ADDRESS_PROOF)
    )

    assert result.fields.full_name == "Test User"
    assert result.extraction_issues == []


def test_unknown_document_is_skipped_without_a_model_call():
    llm = SequenceLLM()
    original = doc("d1", "random text that is not a kyc document")

    result = ExtractionAgent(llm).extract(original)

    assert result is original
    assert result.fields is None
    assert llm.calls == []


def test_model_failure_gives_empty_fields_and_keeps_going():
    llm = SequenceLLM(RuntimeError("timeout"), out(full_name="Test User"))
    state = {
        "documents": [
            typed("d1", ID_CARD_TEXT, DocumentType.IDENTITY_PROOF),
            typed("d2", UTILITY_BILL_TEXT, DocumentType.ADDRESS_PROOF),
        ]
    }

    first, second = ExtractionAgent(llm)(state)["documents"]

    assert first.fields.missing_fields() == ["full_name", "date_of_birth", "id_number"]
    assert first.extraction_issues == ["extractor unavailable"]
    assert second.fields.full_name == "Test User"


def test_input_document_is_not_changed():
    original = typed("d1", ID_CARD_TEXT, DocumentType.IDENTITY_PROOF)
    ExtractionAgent(SequenceLLM(out(full_name="TEST USER"))).extract(original)
    assert original.fields is None


def test_prompt_lists_schema_fields_and_sends_the_text():
    llm = SequenceLLM(out())
    ExtractionAgent(llm).extract(typed("d1", ID_CARD_TEXT, DocumentType.IDENTITY_PROOF))

    system = llm.calls[-1][0].content
    assert "identity_proof" in system
    assert "- id_number" in system
    assert "passport, pan, aadhaar" in system
    assert "Permanent Account Number Card" in llm.last_user_message


def test_long_text_is_cut():
    llm = SequenceLLM(out())
    text = ID_CARD_TEXT + "x" * 500
    ExtractionAgent(llm, max_chars=100).extract(typed("d1", text, DocumentType.IDENTITY_PROOF))
    assert "x" * 101 not in llm.last_user_message


def test_value_in_text_ignores_case_spacing_and_punctuation():
    assert value_in_text("testp 0001-x", "PAN: TESTP0001X")
    assert value_in_text("12 Sample Street, New Delhi", "Address: 12 Sample Street,\nNew Delhi")
    assert not value_in_text("ZZZZZ9999Z", "PAN: TESTP0001X")
    assert not value_in_text("a", "a long text with the letter a")


def test_describe_fields_shows_allowed_values():
    lines = describe_fields(IdentityProof)
    assert "- id_type (one of: passport, pan, aadhaar" in lines
    assert "- full_name" in lines
