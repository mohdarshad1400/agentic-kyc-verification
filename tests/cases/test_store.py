"""The same tests run on the in-memory store and on real Postgres (when available)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest

from kyc_pipeline.cases.models import CaseState
from kyc_pipeline.cases.store import CaseExistsError
from kyc_pipeline.validation.models import Finding, Severity

DAY = date(2026, 6, 15)


def test_create_and_get(store, case_id):
    created = store.create(case_id, DAY, 3)
    assert created.status == CaseState.PROCESSING
    assert created.created_at is not None

    loaded = store.get(case_id)
    assert loaded.document_count == 3
    assert loaded.submitted_on == DAY
    assert store.get("missing") is None


def test_duplicate_case_id_is_rejected(store, case_id):
    store.create(case_id, DAY, 1)
    with pytest.raises(CaseExistsError):
        store.create(case_id, DAY, 1)


def test_save_keeps_findings_and_decision(store, case_id):
    record = store.create(case_id, DAY, 3)
    finding = Finding(rule_id="KYC-ADR-003", severity=Severity.REVIEW, message="Name mismatch")
    store.save(
        record.model_copy(
            update={
                "status": CaseState.APPROVED,
                "findings": [finding],
                "rule_ids": ["KYC-ADR-003"],
                "decided_by": "reviewer",
                "reviewer": "reviewer-1",
                "review_note": "Married name",
            }
        )
    )

    loaded = store.get(case_id)
    assert loaded.status == CaseState.APPROVED
    assert loaded.findings == [finding]
    assert loaded.rule_ids == ["KYC-ADR-003"]
    assert loaded.reviewer == "reviewer-1"


def test_transition_only_from_the_expected_state(store, case_id):
    store.create(case_id, DAY, 1)
    assert not store.transition(case_id, CaseState.NEEDS_REVIEW, CaseState.REVIEWING)
    assert store.transition(case_id, CaseState.PROCESSING, CaseState.NEEDS_REVIEW)
    assert store.get(case_id).status == CaseState.NEEDS_REVIEW
    assert not store.transition("missing", CaseState.NEEDS_REVIEW, CaseState.REVIEWING)


def test_only_one_of_many_racing_transitions_wins(store, case_id):
    store.create(case_id, DAY, 1)
    store.transition(case_id, CaseState.PROCESSING, CaseState.NEEDS_REVIEW)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda _: store.transition(case_id, CaseState.NEEDS_REVIEW, CaseState.REVIEWING),
                range(8),
            )
        )

    assert results.count(True) == 1


def test_review_queue_is_oldest_first(store):
    for case in ("case-a", "case-b", "case-c"):
        store.create(case, DAY, 1)
    for case in ("case-c", "case-a"):
        store.transition(case, CaseState.PROCESSING, CaseState.NEEDS_REVIEW)

    queue = store.list_by_state(CaseState.NEEDS_REVIEW)

    assert [r.case_id for r in queue] == ["case-a", "case-c"]
    assert len(store.list_by_state(CaseState.NEEDS_REVIEW, limit=1)) == 1
