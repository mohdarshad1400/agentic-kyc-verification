import pytest

from kyc_pipeline.agents.validation import (
    ReviewIssue,
    RuleReviewOutput,
    ValidationAgent,
    rule_query,
)
from kyc_pipeline.documents.models import DocumentType
from kyc_pipeline.rules.models import RuleHit
from kyc_pipeline.validation.checks import CODE_CHECKED_RULES
from kyc_pipeline.validation.models import Severity
from tests.agents.mocks import SequenceLLM, doc
from tests.validation.helpers import SUBMITTED, address, clean_case, form, identity

KIND_RULE = RuleHit(
    rule_id="KYC-ADR-002",
    title="Accepted address proof documents",
    text="Accepted address proofs are a utility bill, a bank statement or a rent agreement.",
    source="test",
    score=0.03,
    reranker_score=2.5,
)


class MockRuleSearch:
    def __init__(self, hits_by_type=None, error: Exception | None = None):
        if hits_by_type is None:
            hits_by_type = {DocumentType.ADDRESS_PROOF: [KIND_RULE]}
        self.hits_by_type = hits_by_type
        self.error = error
        self.calls: list[dict] = []

    def search(self, query, doc_type=None, top=5, exclude_ids=frozenset()):
        self.calls.append(
            {"query": query, "doc_type": doc_type, "top": top, "exclude_ids": exclude_ids}
        )
        if self.error:
            raise self.error
        return self.hits_by_type.get(doc_type, [])


def issues(*items: tuple[str, str, str]) -> RuleReviewOutput:
    return RuleReviewOutput(issues=[ReviewIssue(rule_id=r, doc_id=d, issue=i) for r, d, i in items])


def state(documents):
    return {"case_id": "case-1", "submitted_on": SUBMITTED, "documents": documents}


def test_clean_case_with_no_model_issues():
    llm = SequenceLLM(issues())
    findings = ValidationAgent(MockRuleSearch(), llm)(state(clean_case()))["findings"]
    assert findings == []
    assert len(llm.calls) == 1


def test_model_finding_is_kept_as_review():
    llm = SequenceLLM(
        issues(("KYC-ADR-002", "addr-1", "Mobile phone bill is not an accepted kind"))
    )
    findings = ValidationAgent(MockRuleSearch(), llm)(state(clean_case()))["findings"]

    assert len(findings) == 1
    assert findings[0].rule_id == "KYC-ADR-002"
    assert findings[0].severity == Severity.REVIEW
    assert findings[0].source == "llm"
    assert findings[0].doc_ids == ["addr-1"]


def test_model_cannot_cite_rules_that_were_not_retrieved():
    llm = SequenceLLM(
        issues(
            ("KYC-XYZ-999", "addr-1", "made-up rule"),
            ("KYC-ADR-001", "addr-1", "code already checks this rule"),
            ("KYC-ADR-002", "nope-9", "document not in the case"),
            ("KYC-ADR-002", "addr-1", "   "),
        )
    )
    assert ValidationAgent(MockRuleSearch(), llm)(state(clean_case()))["findings"] == []


def test_duplicate_model_findings_are_merged():
    llm = SequenceLLM(
        issues(("KYC-ADR-002", "addr-1", "first"), ("KYC-ADR-002", "addr-1", "second"))
    )
    findings = ValidationAgent(MockRuleSearch(), llm)(state(clean_case()))["findings"]
    assert [f.message for f in findings] == ["first"]


def test_code_findings_stay_when_model_says_nothing():
    llm = SequenceLLM(issues())
    case = [identity(expiry_date="01/01/2020"), address(), form()]
    findings = ValidationAgent(MockRuleSearch(), llm)(state(case))["findings"]
    assert [(f.rule_id, f.severity) for f in findings] == [("KYC-ID-002", Severity.FAIL)]


def test_search_leaves_out_code_checked_rules_and_filters_by_type():
    search = MockRuleSearch()
    ValidationAgent(search, SequenceLLM(issues()))(state(clean_case()))

    assert [c["doc_type"] for c in search.calls] == [
        DocumentType.IDENTITY_PROOF,
        DocumentType.ADDRESS_PROOF,
        DocumentType.ONBOARDING_FORM,
    ]
    assert all(c["exclude_ids"] == CODE_CHECKED_RULES for c in search.calls)


def test_no_model_call_when_no_rules_are_left():
    llm = SequenceLLM()
    search = MockRuleSearch(hits_by_type={})
    assert ValidationAgent(search, llm)(state(clean_case()))["findings"] == []
    assert llm.calls == []


def test_no_model_call_for_unknown_documents_only():
    llm = SequenceLLM()
    search = MockRuleSearch()
    ValidationAgent(search, llm)(state([doc("x-1", "random")]))
    assert search.calls == []
    assert llm.calls == []


@pytest.mark.parametrize("broken", ["search", "llm"])
def test_review_failure_adds_a_review_finding(broken):
    search = MockRuleSearch(error=RuntimeError("down") if broken == "search" else None)
    llm = SequenceLLM(RuntimeError("timeout"))
    findings = ValidationAgent(search, llm)(state(clean_case()))["findings"]

    assert len(findings) == 1
    assert findings[0].rule_id is None
    assert findings[0].severity == Severity.REVIEW


def test_model_sees_masked_ids_and_no_ocr_text():
    llm = SequenceLLM(issues())
    ValidationAgent(MockRuleSearch(), llm)(state(clean_case()))

    system, user = llm.calls[0][0].content, llm.last_user_message
    assert "KYC-ADR-002" in system
    assert "2026-06-15" in system
    assert "TESTP0001X" not in user
    assert "******001X" in user
    assert "synthetic" not in user


def test_rule_query_uses_type_and_kind():
    assert rule_query(address()) == "address proof utility bill requirements"
    assert rule_query(identity()) == "identity proof pan requirements"
    assert rule_query(form()) == "onboarding form requirements"
