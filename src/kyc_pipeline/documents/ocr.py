"""OCR with Azure Document Intelligence.

The prebuilt-layout model returns markdown, which keeps labels next to their values
("Date of Birth: 12/03/1990") and keeps form tables intact. The extraction agent reads
this markdown later.

We also compute the mean word confidence. A blurry phone photo gives low confidence,
and the routing step can send such documents to a human instead of trusting the fields.
"""

import logging
from pathlib import Path

from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeResult, DocumentContentFormat
from azure.core.credentials import AzureKeyCredential

from kyc_pipeline.config import DocumentIntelligenceSettings
from kyc_pipeline.documents.models import OCRResult

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tiff"}
MAX_FILE_MB = 20


class UnsupportedDocumentError(ValueError):
    pass


def check_file(path: Path, max_file_mb: float = MAX_FILE_MB) -> None:
    """Reject files we cannot or should not send to OCR, before paying for the call."""
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise UnsupportedDocumentError(f"Unsupported file type: {path.suffix}")
    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb > max_file_mb:
        raise UnsupportedDocumentError(f"File is {size_mb:.1f} MB; the limit is {max_file_mb} MB")
    if size_mb == 0:
        raise UnsupportedDocumentError("File is empty")


class DocumentIntelligenceOCR:
    def __init__(self, settings: DocumentIntelligenceSettings) -> None:
        self._model_id = settings.model_id
        self._client = DocumentIntelligenceClient(
            endpoint=settings.endpoint,
            credential=AzureKeyCredential(settings.api_key.get_secret_value()),
        )

    def read(self, path: Path) -> OCRResult:
        check_file(path)
        with path.open("rb") as f:
            poller = self._client.begin_analyze_document(
                self._model_id,
                body=f,
                output_content_format=DocumentContentFormat.MARKDOWN,
            )
        result = to_ocr_result(poller.result(), path)
        # File name only, no content: OCR text of an ID document must not reach the logs.
        logger.info(
            "document read",
            extra={
                "extra_fields": {
                    "file": path.name,
                    "pages": result.page_count,
                    "ocr_confidence": result.ocr_confidence,
                }
            },
        )
        return result


def to_ocr_result(result: AnalyzeResult, path: Path) -> OCRResult:
    """Convert the SDK result into our own model. Kept separate so it is easy to test."""
    pages = result.pages or []
    confidences = [
        word.confidence
        for page in pages
        for word in (page.words or [])
        if word.confidence is not None
    ]
    return OCRResult(
        source_path=path.as_posix(),
        text=result.content or "",
        page_count=len(pages),
        ocr_confidence=round(sum(confidences) / len(confidences), 3) if confidences else None,
    )
