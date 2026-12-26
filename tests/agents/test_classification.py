from kyc_pipeline.agents.classification import (
    ClassificationAgent,
    ClassificationOutput,
    evidence_in_text,
)
from kyc_pipeline.documents.models import DocumentType
from tests.agents.mocks import FORM_TEXT, ID_CARD_TEXT, UTILITY_BILL_TEXT, SequenceLLM, doc


def out(doc_type: str, evidence: str) -> ClassificationOutput:
    return ClassificationOutput(document_type=doc_type, evidence=evidence)


def test_classifies_every_document_in_the_case():
    llm = SequenceLLM(
        out("identity_proof", "Permanent Account Number Card"),
        out("address_proof", "Electricity Bill"),
        out("onboarding_form", "Account Opening Form"),
    )
    state = {
        "case_id": "case-1",
        "documents": [doc("d1", ID_CARD_TEXT), doc("d2", UTILITY_BILL_TEXT), doc("d3", FORM_TEXT)],
    }

    documents = ClassificationAgent(llm)(state)["documents"]

    assert [d.doc_type for d in documents] == [
        DocumentType.IDENTITY_PROOF,
        DocumentType.ADDRESS_PROOF,
        DocumentType.ONBOARDING_FORM,
    ]
    assert documents[1].classification_reason == 'Found "Electricity Bill"'


def test_evidence_not_in_text_becomes_unknown():
    llm = SequenceLLM(out("identity_proof", "Passport of India"))
    result = ClassificationAgent(llm).classify(doc("d1", UTILITY_BILL_TEXT))

    assert result.doc_type == DocumentType.UNKNOWN
    assert "evidence is not in the text" in result.classification_reason


def test_evidence_check_ignores_case_and_spacing():
    assert evidence_in_text("permanent   account NUMBER", ID_CARD_TEXT)
    assert not evidence_in_text("ID", ID_CARD_TEXT)  # too short to prove anything
    assert not evidence_in_text("Voter ID Card", ID_CARD_TEXT)


def test_model_saying_unknown_is_kept_without_evidence():
    llm = SequenceLLM(out("unknown", ""))
    result = ClassificationAgent(llm).classify(doc("d1", "Some unrelated letter about a meeting"))
    assert result.doc_type == DocumentType.UNKNOWN


def test_short_text_skips_the_model():
    llm = SequenceLLM()
    result = ClassificationAgent(llm).classify(doc("d1", "  blurry  "))

    assert result.doc_type == DocumentType.UNKNOWN
    assert result.classification_reason == "Too little text to classify"
    assert llm.calls == []


def test_model_failure_marks_document_unknown_and_continues():
    llm = SequenceLLM(TimeoutError("azure timeout"), out("address_proof", "Electricity Bill"))
    state = {"documents": [doc("d1", ID_CARD_TEXT), doc("d2", UTILITY_BILL_TEXT)]}

    documents = ClassificationAgent(llm)(state)["documents"]

    assert documents[0].doc_type == DocumentType.UNKNOWN
    assert documents[0].classification_reason == "Classifier unavailable"
    assert documents[1].doc_type == DocumentType.ADDRESS_PROOF


def test_only_the_start_of_long_text_is_sent():
    long_text = UTILITY_BILL_TEXT + "\n" + ("transaction line\n" * 2000)
    llm = SequenceLLM(out("address_proof", "Electricity Bill"))

    ClassificationAgent(llm, max_chars=500).classify(doc("d1", long_text))

    assert len(llm.last_user_message) < 600
    assert "Electricity Bill" in llm.last_user_message


def test_original_document_is_not_changed():
    original = doc("d1", ID_CARD_TEXT)
    llm = SequenceLLM(out("identity_proof", "Permanent Account Number Card"))

    ClassificationAgent(llm).classify(original)

    assert original.doc_type == DocumentType.UNKNOWN


def test_agent_builds_from_azure_chat_model():
    from pydantic import SecretStr

    from kyc_pipeline.config import AzureOpenAISettings
    from kyc_pipeline.core.llm import build_chat_model

    settings = AzureOpenAISettings(
        endpoint="https://example.openai.azure.com/", api_key=SecretStr("dummy")
    )
    agent = ClassificationAgent.from_chat_model(build_chat_model(settings))
    assert isinstance(agent, ClassificationAgent)
