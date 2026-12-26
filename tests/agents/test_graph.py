"""End-to-end tests of the case graph. All document text is synthetic; LLMs are mocks."""

import logging
from datetime import date

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from kyc_pipeline.agents.classification import ClassificationAgent, ClassificationOutput
from kyc_pipeline.agents.decisions import CaseStatus
from kyc_pipeline.agents.extraction import ExtractedField, ExtractionAgent, ExtractionOutput
from kyc_pipeline.agents.graph import build_graph, case_config, checkpoint_serializer
from kyc_pipeline.agents.validation import RuleReviewOutput, ValidationAgent
from kyc_pipeline.validation.models import Finding, Severity
from tests.agents.mocks import SequenceLLM, doc

SUBMITTED = date(2026, 6, 15)

ID_TEXT = """INCOME TAX DEPARTMENT
Permanent Account Number Card
Name: TEST USER
Date of Birth: 01/01/1990
TESTP0001X"""

FORM_TEXT = """Customer Account Opening Form
Full Name: Test User
Date of Birth: 01/01/1990
Address: 12 Sample Street
PAN: TESTP0001X
Signature: present"""


def bill_text(name: str) -> str:
    return f"""Sample Power Ltd
Electricity Bill
Bill date: 01/06/2026
Customer: {name}
Address: 12 Sample Street, New Delhi 110001"""


def fields(**pairs: str) -> ExtractionOutput:
    return ExtractionOutput(fields=[ExtractedField(name=k, value=v) for k, v in pairs.items()])


class NoRules:
    """Rule search that finds nothing, so the validation agent makes no model call."""

    def search(self, query, doc_type=None, top=5, exclude_ids=frozenset()):
        return []


class Counting:
    def __init__(self, node):
        self.node = node
        self.calls = 0

    def __call__(self, state):
        self.calls += 1
        return self.node(state)


def real_agents_graph(name_on_bill: str):
    classifier = Counting(
        ClassificationAgent(
            SequenceLLM(
                ClassificationOutput(
                    document_type="identity_proof", evidence="Permanent Account Number Card"
                ),
                ClassificationOutput(document_type="address_proof", evidence="Electricity Bill"),
                ClassificationOutput(
                    document_type="onboarding_form", evidence="Account Opening Form"
                ),
            )
        )
    )
    extractor = ExtractionAgent(
        SequenceLLM(
            fields(
                id_type="pan",
                full_name="TEST USER",
                date_of_birth="01/01/1990",
                id_number="TESTP0001X",
            ),
            fields(
                document_kind="utility_bill",
                full_name=name_on_bill,
                address_line="12 Sample Street, New Delhi",
                postal_code="110001",
                document_date="01/06/2026",
            ),
            fields(
                full_name="Test User",
                date_of_birth="01/01/1990",
                address_line="12 Sample Street",
                declared_id_number="TESTP0001X",
                signature_present="true",
            ),
        )
    )
    validator = ValidationAgent(NoRules(), SequenceLLM(RuleReviewOutput(issues=[])))
    graph = build_graph(
        classifier, extractor, validator, InMemorySaver(serde=checkpoint_serializer())
    )
    case = {
        "case_id": "case-1",
        "submitted_on": SUBMITTED,
        "documents": [
            doc("id-1", ID_TEXT),
            doc("addr-1", bill_text(name_on_bill)),
            doc("form-1", FORM_TEXT),
        ],
    }
    return graph, case, classifier


def stub_graph(findings: list[Finding]):
    def passthrough(state):
        return {}

    def validator(state):
        return {"findings": findings}

    graph = build_graph(
        passthrough, passthrough, validator, InMemorySaver(serde=checkpoint_serializer())
    )
    return graph, {"case_id": "case-2", "submitted_on": SUBMITTED, "documents": []}


# --- full pipeline with the real agents ----------------------------------------


def test_clean_case_is_approved_without_a_person():
    graph, case, _ = real_agents_graph("Test User")

    result = graph.invoke(case, case_config("case-1"))

    assert "__interrupt__" not in result
    assert result["findings"] == []
    assert result["final_status"] == CaseStatus.APPROVED
    assert result["decided_by"] == "system"


def test_mismatch_pauses_for_review_and_resumes():
    graph, case, classifier = real_agents_graph("Other Person")
    config = case_config("case-1")

    paused = graph.invoke(case, config)

    request = paused["__interrupt__"][0].value
    assert [f["rule_id"] for f in request["findings"]] == ["KYC-ADR-003"]
    assert "Other Person" not in str(request)
    assert graph.get_state(config).next == ("human_review",)

    done = graph.invoke(
        Command(resume={"reviewer": "reviewer-1", "decision": "approved", "note": "Married name"}),
        config,
    )

    assert done["final_status"] == CaseStatus.APPROVED
    assert done["decided_by"] == "reviewer"
    assert done["review"].note == "Married name"
    # The saved state was used; earlier agents did not run again.
    assert classifier.calls == 1


def test_checkpoint_loads_without_unregistered_type_warnings(caplog):
    graph, case, _ = real_agents_graph("Other Person")
    config = case_config("case-1")
    graph.invoke(case, config)

    with caplog.at_level(logging.WARNING):
        state = graph.get_state(config)

    assert state.values["documents"][0].fields.full_name == "Test User"
    assert "unregistered" not in caplog.text.lower()


# --- branches -------------------------------------------------------------------


def test_fail_only_case_is_rejected_by_the_system():
    graph, case = stub_graph([Finding(rule_id="KYC-ID-002", severity=Severity.FAIL, message="x")])

    result = graph.invoke(case, case_config("case-2"))

    assert result["final_status"] == CaseStatus.REJECTED
    assert result["decided_by"] == "system"


def test_invalid_review_answer_keeps_the_case_paused():
    graph, case = stub_graph(
        [Finding(rule_id="KYC-GEN-002", severity=Severity.REVIEW, message="x")]
    )
    config = case_config("case-2")
    graph.invoke(case, config)

    again = graph.invoke(Command(resume={"decision": "approved"}), config)

    assert "invalid review answer" in again["__interrupt__"][0].value["error"]
    assert graph.get_state(config).next == ("human_review",)
    done = graph.invoke(Command(resume={"reviewer": "r1", "decision": "rejected"}), config)
    assert done["final_status"] == CaseStatus.REJECTED


def test_approving_over_a_failed_rule_needs_a_note():
    graph, case = stub_graph(
        [
            Finding(rule_id="KYC-ID-002", severity=Severity.FAIL, message="x"),
            Finding(rule_id="KYC-GEN-002", severity=Severity.REVIEW, message="y"),
        ]
    )
    config = case_config("case-2")
    graph.invoke(case, config)

    again = graph.invoke(Command(resume={"reviewer": "r1", "decision": "approved"}), config)
    assert again["__interrupt__"][0].value["error"] == (
        "approving a case with failed rules needs a note"
    )

    done = graph.invoke(
        Command(
            resume={"reviewer": "r1", "decision": "approved", "note": "Expiry misread; ID valid"}
        ),
        config,
    )
    assert done["final_status"] == CaseStatus.APPROVED


def test_cases_do_not_share_state():
    graph, case = stub_graph(
        [Finding(rule_id="KYC-GEN-002", severity=Severity.REVIEW, message="x")]
    )
    graph.invoke(case, case_config("case-a"))
    graph.invoke({**case, "case_id": "case-b"}, case_config("case-b"))

    graph.invoke(Command(resume={"reviewer": "r1", "decision": "rejected"}), case_config("case-a"))

    assert graph.get_state(case_config("case-a")).next == ()
    assert graph.get_state(case_config("case-b")).next == ("human_review",)
