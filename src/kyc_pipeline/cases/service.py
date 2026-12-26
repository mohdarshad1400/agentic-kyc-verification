"""Case service: runs cases through the graph and keeps the case records in step.

The API and the MCP server both call this class, so the rules live in one place.

Lifecycle of a case:

    processing -> approved / rejected                    (closed by the system)
    processing -> needs_review -> reviewing -> approved / rejected   (closed by a person)
    processing -> failed                                 (an agent or service crashed)

When a case closes, its LangGraph checkpoint is deleted. The checkpoint holds the OCR
text and extracted fields; it is only needed while the case can still resume. The
summary record (status, findings without values, who decided) is kept.
"""

import logging
import tempfile
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from langgraph.types import Command

from kyc_pipeline.agents.graph import case_config
from kyc_pipeline.agents.state import CaseDocument
from kyc_pipeline.cases.models import CLOSED_STATES, CaseRecord, CaseState
from kyc_pipeline.cases.store import CaseStore
from kyc_pipeline.documents.models import OCRResult
from kyc_pipeline.documents.ocr import check_file

logger = logging.getLogger(__name__)

MAX_DOCUMENTS = 10


class CaseNotFoundError(Exception):
    pass


class CaseNotAwaitingReviewError(Exception):
    pass


class ReviewRejectedError(ValueError):
    """The reviewer's answer was not accepted; the case is still waiting."""


class CaseProcessingError(Exception):
    pass


class CaseService:
    def __init__(
        self,
        graph: Any,
        store: CaseStore,
        checkpointer: Any,
        read_document: Callable[[Path], OCRResult] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        self._graph = graph
        self._store = store
        self._checkpointer = checkpointer
        self._read_document = read_document
        self._on_close = on_close

    # --- starting a case ----------------------------------------------------------

    def start_case_from_files(
        self, case_id: str, files: list[tuple[str, bytes]], submitted_on: date
    ) -> CaseRecord:
        """OCR uploaded files, then run the case. Files are written to a temporary folder
        that is deleted afterwards, so uploaded documents are not left on disk."""
        if self._read_document is None:
            raise RuntimeError("no OCR reader configured")
        if not 1 <= len(files) <= MAX_DOCUMENTS:
            raise ValueError(f"send between 1 and {MAX_DOCUMENTS} documents")

        with tempfile.TemporaryDirectory(prefix="kyc-") as folder:
            paths = []
            for index, (name, content) in enumerate(files, start=1):
                # Our own file name; only the extension comes from the upload.
                path = Path(folder) / f"doc-{index}{Path(name).suffix.lower()}"
                path.write_bytes(content)
                check_file(path)
                paths.append(path)
            ocr_results = [self._read_document(p) for p in paths]
        return self.start_case(case_id, ocr_results, submitted_on)

    def start_case(
        self, case_id: str, ocr_results: list[OCRResult], submitted_on: date
    ) -> CaseRecord:
        record = self._store.create(case_id, submitted_on, len(ocr_results))
        documents = [
            CaseDocument(doc_id=f"doc-{i}", ocr=ocr) for i, ocr in enumerate(ocr_results, start=1)
        ]
        state = {"case_id": case_id, "submitted_on": submitted_on, "documents": documents}
        try:
            result = self._graph.invoke(state, case_config(case_id))
        except Exception as exc:
            logger.exception("case failed", extra={"extra_fields": {"case": case_id}})
            self._store.save(record.model_copy(update={"status": CaseState.FAILED}))
            raise CaseProcessingError(case_id) from exc
        return self._record_result(record, result)

    # --- human review -------------------------------------------------------------

    def submit_review(self, case_id: str, answer: dict) -> CaseRecord:
        record = self.get_case(case_id)
        # Atomic: if two reviewers answer at once, only one gets past this line.
        if not self._store.transition(case_id, CaseState.NEEDS_REVIEW, CaseState.REVIEWING):
            raise CaseNotAwaitingReviewError(case_id)

        try:
            result = self._graph.invoke(Command(resume=answer), case_config(case_id))
        except Exception as exc:
            self._store.transition(case_id, CaseState.REVIEWING, CaseState.NEEDS_REVIEW)
            logger.exception(
                "review could not be applied", extra={"extra_fields": {"case": case_id}}
            )
            raise CaseProcessingError(case_id) from exc

        if "__interrupt__" in result:
            # The review node asked again: the answer was not valid. The case waits.
            self._store.transition(case_id, CaseState.REVIEWING, CaseState.NEEDS_REVIEW)
            error = result["__interrupt__"][0].value.get("error", "review not accepted")
            raise ReviewRejectedError(error)
        return self._record_result(record, result)

    # --- reading ------------------------------------------------------------------

    def get_case(self, case_id: str) -> CaseRecord:
        record = self._store.get(case_id)
        if record is None:
            raise CaseNotFoundError(case_id)
        return record

    def review_queue(self, limit: int = 50) -> list[CaseRecord]:
        return self._store.list_by_state(CaseState.NEEDS_REVIEW, limit)

    def close(self) -> None:
        if self._on_close:
            self._on_close()

    # --- helpers ------------------------------------------------------------------

    def _record_result(self, record: CaseRecord, result: dict) -> CaseRecord:
        findings = result.get("findings", [])
        decision = result.get("decision")
        update = {
            "findings": findings,
            "rule_ids": decision.rule_ids if decision else [],
        }
        if "__interrupt__" in result:
            update["status"] = CaseState.NEEDS_REVIEW
        else:
            review = result.get("review")
            update |= {
                "status": CaseState(result["final_status"].value),
                "decided_by": result["decided_by"],
                "reviewer": review.reviewer if review else None,
                "review_note": (review.note or None) if review else None,
            }

        updated = record.model_copy(update=update)
        self._store.save(updated)
        if updated.status in CLOSED_STATES:
            self._checkpointer.delete_thread(record.case_id)

        logger.info(
            "case saved",
            extra={
                "extra_fields": {
                    "case": record.case_id,
                    "status": updated.status.value,
                    "rule_ids": updated.rule_ids,
                }
            },
        )
        return self._store.get(record.case_id) or updated
