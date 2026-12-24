import pytest

from kyc_pipeline.agents.decisions import CaseStatus, RoutingDecision
from kyc_pipeline.agents.review import InvalidReviewError, parse_review
from kyc_pipeline.agents.routing import decide, next_step, route_case
from kyc_pipeline.validation.models import Finding, Severity


def finding(rule_id: str | None, severity: Severity) -> Finding:
    return Finding(rule_id=rule_id, severity=severity, message="synthetic")


def test_no_findings_is_approved():
    decision = decide([])
    assert decision.status == CaseStatus.APPROVED
    assert decision.rule_ids == []


def test_fail_only_is_rejected():
    decision = decide([finding("KYC-ID-002", Severity.FAIL)])
    assert decision.status == CaseStatus.REJECTED
    assert decision.rule_ids == ["KYC-ID-002"]


def test_review_wins_over_fail():
    decision = decide(
        [finding("KYC-ID-002", Severity.FAIL), finding("KYC-GEN-002", Severity.REVIEW)]
    )
    assert decision.status == CaseStatus.NEEDS_REVIEW
    assert decision.rule_ids == ["KYC-GEN-002", "KYC-ID-002"]


def test_model_review_failure_is_named():
    decision = decide([finding(None, Severity.REVIEW)])
    assert decision.rule_ids == ["model-review"]


def test_route_case_and_next_step():
    update = route_case({"case_id": "c1", "findings": []})
    assert update["decision"].status == CaseStatus.APPROVED
    assert next_step(update) == "finalize"

    review = RoutingDecision(status=CaseStatus.NEEDS_REVIEW, explanation="x")
    assert next_step({"decision": review}) == "human_review"


def test_parse_review_rules():
    fail = {"findings": [finding("KYC-ID-002", Severity.FAIL)]}
    assert parse_review({"reviewer": "r1", "decision": "rejected"}, fail).decision == "rejected"
    with pytest.raises(InvalidReviewError, match="needs a note"):
        parse_review({"reviewer": "r1", "decision": "approved", "note": "  "}, fail)
    with pytest.raises(InvalidReviewError, match="invalid review answer"):
        parse_review({"reviewer": "", "decision": "approved"}, {})
    with pytest.raises(InvalidReviewError):
        parse_review({"reviewer": "r1", "decision": "maybe"}, {})
