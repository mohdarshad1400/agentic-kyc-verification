"""Human-in-the-loop review and the final decision.

`human_review` pauses the graph with LangGraph's `interrupt()`. The case state is saved
by the checkpointer under the case ID, so the case can wait hours or days for a reviewer,
and the server can restart in between. The reviewer's answer resumes the graph with
`Command(resume={...})`.

Important: when the graph resumes, this node runs again from the top, and `interrupt()`
then returns the reviewer's answer. So nothing before `interrupt()` may have side
effects (no emails, no database writes), or they would happen twice.

A bad answer (no reviewer name, approving a failed rule without a note) does not raise.
Raising would fail the run, and LangGraph would keep the bad answer as the resume value.
Instead the node asks again with `interrupt()`, adding the error to the request, so the
case stays paused until a valid answer comes.
"""

import logging

from langgraph.types import interrupt
from pydantic import ValidationError

from kyc_pipeline.agents.decisions import CaseStatus, ReviewDecision
from kyc_pipeline.agents.state import KYCState
from kyc_pipeline.validation.models import Severity

logger = logging.getLogger(__name__)


class InvalidReviewError(ValueError):
    pass


def review_request(state: KYCState) -> dict:
    """What the reviewer is shown. Findings never contain field values, so this is safe
    to store and send; the reviewer opens the documents themselves to see the values."""
    return {
        "case_id": state.get("case_id"),
        "explanation": state["decision"].explanation,
        "findings": [f.model_dump(mode="json") for f in state.get("findings", [])],
        "documents": [
            {"doc_id": d.doc_id, "doc_type": d.doc_type.value} for d in state.get("documents", [])
        ],
    }


def parse_review(answer: object, state: KYCState) -> ReviewDecision:
    try:
        review = ReviewDecision.model_validate(answer)
    except ValidationError as exc:
        raise InvalidReviewError(f"invalid review answer: {exc}") from exc

    has_fail = any(f.severity == Severity.FAIL for f in state.get("findings", []))
    if review.decision == "approved" and has_fail and not review.note.strip():
        # Approving over a rule the code says is broken must be explained, for the audit.
        raise InvalidReviewError("approving a case with failed rules needs a note")
    return review


def human_review(state: KYCState) -> dict:
    request = review_request(state)
    while True:
        answer = interrupt(request)
        try:
            review = parse_review(answer, state)
            break
        except InvalidReviewError as exc:
            request = {**request, "error": str(exc)}
    logger.info(
        "case reviewed",
        extra={
            "extra_fields": {
                "case": state.get("case_id"),
                "reviewer": review.reviewer,
                "decision": review.decision,
            }
        },
    )
    return {"review": review}


def finalize(state: KYCState) -> dict:
    review = state.get("review")
    if review is not None:
        status, decided_by = CaseStatus(review.decision), "reviewer"
    else:
        status, decided_by = state["decision"].status, "system"

    logger.info(
        "case closed",
        extra={
            "extra_fields": {
                "case": state.get("case_id"),
                "status": status.value,
                "decided_by": decided_by,
            }
        },
    )
    return {"final_status": status, "decided_by": decided_by}
