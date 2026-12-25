from datetime import date

import pytest
from langgraph.checkpoint.postgres import PostgresSaver

from kyc_pipeline.agents.graph import case_config, checkpoint_serializer
from kyc_pipeline.cases.models import CaseState
from kyc_pipeline.cases.service import (
    CaseNotAwaitingReviewError,
    CaseNotFoundError,
    CaseProcessingError,
    ReviewRejectedError,
)
from kyc_pipeline.cases.store import CaseExistsError, PostgresCaseStore
from kyc_pipeline.documents.ocr import UnsupportedDocumentError
from tests.cases.helpers import make_service, ocr

DAY = date(2026, 6, 15)
APPROVE = {"reviewer": "reviewer-1", "decision": "approved", "note": "Checked the scan"}


def test_clean_case_is_closed_by_the_system(case_id):
    service = make_service()
    record = service.start_case(case_id, [ocr("all good")], DAY)

    assert record.status == CaseState.APPROVED
    assert record.decided_by == "system"
    assert record.findings == []


def test_closed_case_checkpoint_is_deleted(case_id):
    service = make_service()
    service.start_case(case_id, [ocr("all good")], DAY)
    # The checkpoint held the OCR text; once the case is closed it is gone.
    assert service._graph.get_state(case_config(case_id)).values == {}


def test_broken_rule_is_rejected(case_id):
    record = make_service().start_case(case_id, [ocr("BROKEN-RULE")], DAY)
    assert record.status == CaseState.REJECTED
    assert record.rule_ids == ["KYC-ID-002"]


def test_review_case_waits_then_closes(case_id):
    service = make_service()
    waiting = service.start_case(case_id, [ocr("NEEDS-REVIEW")], DAY)

    assert waiting.status == CaseState.NEEDS_REVIEW
    assert [r.case_id for r in service.review_queue()] == [case_id]

    done = service.submit_review(case_id, APPROVE)

    assert done.status == CaseState.APPROVED
    assert done.decided_by == "reviewer"
    assert done.reviewer == "reviewer-1"
    assert done.review_note == "Checked the scan"
    assert service.review_queue() == []


def test_rejected_review_answer_keeps_the_case_waiting(case_id):
    service = make_service()
    service.start_case(case_id, [ocr("NEEDS-REVIEW BROKEN-RULE")], DAY)

    with pytest.raises(ReviewRejectedError, match="needs a note"):
        service.submit_review(case_id, {"reviewer": "r1", "decision": "approved"})

    assert service.get_case(case_id).status == CaseState.NEEDS_REVIEW
    done = service.submit_review(case_id, APPROVE)
    assert done.status == CaseState.APPROVED


def test_review_of_a_closed_case_is_refused(case_id):
    service = make_service()
    service.start_case(case_id, [ocr("all good")], DAY)
    with pytest.raises(CaseNotAwaitingReviewError):
        service.submit_review(case_id, APPROVE)


def test_unknown_case(case_id):
    with pytest.raises(CaseNotFoundError):
        make_service().get_case(case_id)
    with pytest.raises(CaseNotFoundError):
        make_service().submit_review(case_id, APPROVE)


def test_same_case_id_twice_is_refused(case_id):
    service = make_service()
    service.start_case(case_id, [ocr("all good")], DAY)
    with pytest.raises(CaseExistsError):
        service.start_case(case_id, [ocr("all good")], DAY)


def test_crash_marks_the_case_failed(case_id):
    service = make_service()
    with pytest.raises(CaseProcessingError):
        service.start_case(case_id, [ocr("CRASH")], DAY)
    assert service.get_case(case_id).status == CaseState.FAILED


def test_start_from_files_runs_ocr(case_id):
    service = make_service()
    record = service.start_case_from_files(
        case_id, [("id.pdf", b"NEEDS-REVIEW"), ("bill.PNG", b"bill")], DAY
    )
    assert record.status == CaseState.NEEDS_REVIEW
    assert record.document_count == 2


@pytest.mark.parametrize(
    ("files", "error"),
    [
        ([("id.exe", b"x")], UnsupportedDocumentError),
        ([("id.pdf", b"")], UnsupportedDocumentError),
        ([], ValueError),
        ([("d.pdf", b"x")] * 11, ValueError),
    ],
)
def test_bad_uploads_are_refused_before_a_case_is_created(case_id, files, error):
    service = make_service()
    with pytest.raises(error):
        service.start_case_from_files(case_id, files, DAY)
    with pytest.raises(CaseNotFoundError):
        service.get_case(case_id)


def test_paused_case_survives_a_restart_with_postgres(pg_pool, case_id):
    """Pause a case, throw away the service, build a new one on the same database, and
    resume. This is what lets a case wait for a reviewer across server restarts."""
    first = make_service(
        PostgresCaseStore(pg_pool), PostgresSaver(pg_pool, serde=checkpoint_serializer())
    )
    first._checkpointer.setup()
    first.start_case(case_id, [ocr("NEEDS-REVIEW")], DAY)
    del first

    second = make_service(
        PostgresCaseStore(pg_pool), PostgresSaver(pg_pool, serde=checkpoint_serializer())
    )
    assert second.get_case(case_id).status == CaseState.NEEDS_REVIEW

    done = second.submit_review(case_id, APPROVE)

    assert done.status == CaseState.APPROVED
    assert second._graph.get_state(case_config(case_id)).values == {}
