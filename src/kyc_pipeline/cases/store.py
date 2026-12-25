"""Case records in Postgres, plus an in-memory store with the same interface for tests."""

import json
import threading
from datetime import UTC, date, datetime
from typing import Protocol

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from kyc_pipeline.cases.models import CaseRecord, CaseState


def open_pool(database_url: str, max_size: int = 10) -> ConnectionPool:
    # The LangGraph Postgres checkpointer needs autocommit and dict rows.
    return ConnectionPool(
        database_url,
        min_size=1,
        max_size=max_size,
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": 0},
        open=True,
    )


class CaseExistsError(Exception):
    pass


class CaseStore(Protocol):
    def create(self, case_id: str, submitted_on: date, document_count: int) -> CaseRecord: ...
    def get(self, case_id: str) -> CaseRecord | None: ...
    def save(self, record: CaseRecord) -> None: ...
    def transition(self, case_id: str, from_state: CaseState, to_state: CaseState) -> bool: ...
    def list_by_state(self, state: CaseState, limit: int = 50) -> list[CaseRecord]: ...


class MemoryCaseStore:
    def __init__(self) -> None:
        self._records: dict[str, CaseRecord] = {}
        self._lock = threading.Lock()

    def create(self, case_id: str, submitted_on: date, document_count: int) -> CaseRecord:
        with self._lock:
            if case_id in self._records:
                raise CaseExistsError(case_id)
            now = datetime.now(UTC)
            record = CaseRecord(
                case_id=case_id,
                status=CaseState.PROCESSING,
                submitted_on=submitted_on,
                document_count=document_count,
                created_at=now,
                updated_at=now,
            )
            self._records[case_id] = record
            return record.model_copy()

    def get(self, case_id: str) -> CaseRecord | None:
        record = self._records.get(case_id)
        return record.model_copy() if record else None

    def save(self, record: CaseRecord) -> None:
        with self._lock:
            self._records[record.case_id] = record.model_copy(
                update={"updated_at": datetime.now(UTC)}
            )

    def transition(self, case_id: str, from_state: CaseState, to_state: CaseState) -> bool:
        with self._lock:
            record = self._records.get(case_id)
            if record is None or record.status != from_state:
                return False
            self._records[case_id] = record.model_copy(
                update={"status": to_state, "updated_at": datetime.now(UTC)}
            )
            return True

    def list_by_state(self, state: CaseState, limit: int = 50) -> list[CaseRecord]:
        records = [r for r in self._records.values() if r.status == state]
        return [r.model_copy() for r in sorted(records, key=lambda r: r.created_at)[:limit]]


# Separate statements: with prepared statements on, Postgres runs one command per call.
SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS kyc_cases (
    case_id        TEXT PRIMARY KEY,
    status         TEXT NOT NULL,
    submitted_on   DATE NOT NULL,
    document_count INTEGER NOT NULL,
    decided_by     TEXT,
    reviewer       TEXT,
    review_note    TEXT,
    rule_ids       TEXT[] NOT NULL DEFAULT '{}',
    findings       JSONB NOT NULL DEFAULT '[]',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
)""",
    # The review queue reads only waiting cases, oldest first.
    """CREATE INDEX IF NOT EXISTS kyc_cases_review_queue
    ON kyc_cases (created_at) WHERE status = 'needs_review'""",
)

COLUMNS = (
    "case_id, status, submitted_on, document_count, decided_by, reviewer, review_note, "
    "rule_ids, findings, created_at, updated_at"
)


class PostgresCaseStore:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def setup(self) -> None:
        with self._pool.connection() as conn:
            for statement in SCHEMA:
                conn.execute(statement)

    def create(self, case_id: str, submitted_on: date, document_count: int) -> CaseRecord:
        with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""INSERT INTO kyc_cases (case_id, status, submitted_on, document_count)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (case_id) DO NOTHING
                    RETURNING {COLUMNS}""",
                (case_id, CaseState.PROCESSING.value, submitted_on, document_count),
            )
            row = cur.fetchone()
        if row is None:
            raise CaseExistsError(case_id)
        return CaseRecord(**row)

    def get(self, case_id: str) -> CaseRecord | None:
        with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(f"SELECT {COLUMNS} FROM kyc_cases WHERE case_id = %s", (case_id,))
            row = cur.fetchone()
        return CaseRecord(**row) if row else None

    def save(self, record: CaseRecord) -> None:
        findings = json.dumps([f.model_dump(mode="json") for f in record.findings])
        with self._pool.connection() as conn:
            conn.execute(
                """UPDATE kyc_cases
                   SET status = %s, decided_by = %s, reviewer = %s, review_note = %s,
                       rule_ids = %s, findings = %s::jsonb, updated_at = now()
                   WHERE case_id = %s""",
                (
                    record.status.value,
                    record.decided_by,
                    record.reviewer,
                    record.review_note,
                    record.rule_ids,
                    findings,
                    record.case_id,
                ),
            )

    def transition(self, case_id: str, from_state: CaseState, to_state: CaseState) -> bool:
        """Change the state only if it is still `from_state`, in one statement.

        Two requests racing for the same case both run this UPDATE; Postgres lets only
        one of them match the old state, so only one wins.
        """
        with self._pool.connection() as conn:
            cur = conn.execute(
                """UPDATE kyc_cases SET status = %s, updated_at = now()
                   WHERE case_id = %s AND status = %s""",
                (to_state.value, case_id, from_state.value),
            )
            return cur.rowcount == 1

    def list_by_state(self, state: CaseState, limit: int = 50) -> list[CaseRecord]:
        with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""SELECT {COLUMNS} FROM kyc_cases WHERE status = %s
                    ORDER BY created_at LIMIT %s""",
                (state.value, limit),
            )
            return [CaseRecord(**row) for row in cur.fetchall()]
