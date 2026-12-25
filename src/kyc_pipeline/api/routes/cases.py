"""Case endpoints: start a case from uploaded documents, read it, and review it.

The endpoints are plain `def`, not `async def`: OCR, model calls and Postgres are
blocking, and FastAPI runs plain functions in a thread pool so the server keeps
answering other requests meanwhile.

No authentication in this rebuild. In a real deployment these routes sit behind the
company's login, and the reviewer name comes from the signed-in user, not the body.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status

from kyc_pipeline.agents.decisions import ReviewDecision
from kyc_pipeline.api.dependencies import get_case_service
from kyc_pipeline.cases.models import CaseRecord
from kyc_pipeline.cases.service import (
    MAX_DOCUMENTS,
    CaseNotAwaitingReviewError,
    CaseNotFoundError,
    CaseProcessingError,
    CaseService,
    ReviewRejectedError,
)
from kyc_pipeline.documents.ocr import UnsupportedDocumentError

router = APIRouter(tags=["cases"])

Service = Annotated[CaseService, Depends(get_case_service)]


def _get(service: CaseService, case_id: str) -> CaseRecord:
    try:
        return service.get_case(case_id)
    except CaseNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "case not found") from None


@router.post("/cases", response_model=CaseRecord, status_code=status.HTTP_201_CREATED)
def create_case(
    service: Service,
    files: Annotated[list[UploadFile], File(description="Identity proof, address proof, form")],
) -> CaseRecord:
    if len(files) > MAX_DOCUMENTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"at most {MAX_DOCUMENTS} files")
    uploads = [(f.filename or "upload", f.file.read()) for f in files]
    case_id = f"case-{uuid.uuid4().hex[:12]}"
    try:
        return service.start_case_from_files(case_id, uploads, date.today())
    except (UnsupportedDocumentError, ValueError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except CaseProcessingError:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"case {case_id} could not be processed"
        ) from None


@router.get("/cases/{case_id}", response_model=CaseRecord)
def get_case(case_id: str, service: Service) -> CaseRecord:
    return _get(service, case_id)


@router.get("/reviews", response_model=list[CaseRecord])
def review_queue(
    service: Service, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[CaseRecord]:
    """Cases waiting for a person, oldest first."""
    return service.review_queue(limit)


@router.post("/cases/{case_id}/review", response_model=CaseRecord)
def review_case(case_id: str, review: ReviewDecision, service: Service) -> CaseRecord:
    _get(service, case_id)
    try:
        return service.submit_review(case_id, review.model_dump())
    except CaseNotAwaitingReviewError:
        raise HTTPException(status.HTTP_409_CONFLICT, "case is not waiting for review") from None
    except ReviewRejectedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except CaseProcessingError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "review could not be applied") from None
