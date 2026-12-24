"""Routing agent: decides where a validated case goes.

This step is plain code, with no model call. The decision has to be the same every time
for the same findings and easy to explain to an auditor, and the rules are simple:

- no findings                  -> approved automatically
- any REVIEW finding           -> a person decides (even if there are FAIL findings too)
- only FAIL findings           -> rejected; the customer is asked for valid documents

Why REVIEW wins over FAIL: a FAIL can rest on a misread value. If the expiry date was
read from a blurry scan (a REVIEW finding), the "expired" FAIL may be wrong, so a
person should look before the case is rejected.
"""

import logging

from kyc_pipeline.agents.decisions import CaseStatus, RoutingDecision
from kyc_pipeline.agents.state import KYCState
from kyc_pipeline.validation.models import Finding, Severity

logger = logging.getLogger(__name__)


def _rule_ids(findings: list[Finding]) -> list[str]:
    return sorted({f.rule_id or "model-review" for f in findings})


def decide(findings: list[Finding]) -> RoutingDecision:
    review = [f for f in findings if f.severity == Severity.REVIEW]
    fail = [f for f in findings if f.severity == Severity.FAIL]

    if review:
        return RoutingDecision(
            status=CaseStatus.NEEDS_REVIEW,
            rule_ids=_rule_ids(findings),
            explanation=f"{len(review)} finding(s) need a person to check",
        )
    if fail:
        return RoutingDecision(
            status=CaseStatus.REJECTED,
            rule_ids=_rule_ids(fail),
            explanation=f"Case breaks {len(fail)} rule(s) with a clear answer",
        )
    return RoutingDecision(status=CaseStatus.APPROVED, explanation="All checks passed")


def route_case(state: KYCState) -> dict:
    decision = decide(state.get("findings", []))
    logger.info(
        "case routed",
        extra={
            "extra_fields": {
                "case": state.get("case_id"),
                "status": decision.status.value,
                "rule_ids": decision.rule_ids,
            }
        },
    )
    return {"decision": decision}


def next_step(state: KYCState) -> str:
    """Name of the next graph node."""
    if state["decision"].status == CaseStatus.NEEDS_REVIEW:
        return "human_review"
    return "finalize"
