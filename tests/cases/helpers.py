"""In-memory case service for tests. Document text is synthetic.

The agents are replaced by simple nodes: the validator reads markers in the OCR text
("NEEDS-REVIEW", "BROKEN-RULE", "CRASH") to decide which findings to return, so each
test can pick the path a case takes.
"""

import os
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from kyc_pipeline.agents.graph import build_graph, checkpoint_serializer
from kyc_pipeline.cases.service import CaseService
from kyc_pipeline.cases.store import MemoryCaseStore
from kyc_pipeline.documents.models import OCRResult
from kyc_pipeline.validation.models import Finding, Severity

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def passthrough(state):
    return {}


def marker_validator(state):
    text = " ".join(d.ocr.text for d in state["documents"])
    if "CRASH" in text:
        raise RuntimeError("validator crashed")
    findings = []
    if "BROKEN-RULE" in text:
        findings.append(Finding(rule_id="KYC-ID-002", severity=Severity.FAIL, message="Expired"))
    if "NEEDS-REVIEW" in text:
        findings.append(
            Finding(rule_id="KYC-ADR-003", severity=Severity.REVIEW, message="Name mismatch")
        )
    return {"findings": findings}


def read_text_file(path: Path) -> OCRResult:
    return OCRResult(source_path=path.name, text=path.read_bytes().decode(), ocr_confidence=0.99)


def ocr(text: str) -> OCRResult:
    return OCRResult(source_path="doc.pdf", text=text, ocr_confidence=0.99)


def make_service(store=None, checkpointer=None) -> CaseService:
    checkpointer = checkpointer or InMemorySaver(serde=checkpoint_serializer())
    graph = build_graph(passthrough, passthrough, marker_validator, checkpointer)
    return CaseService(graph, store or MemoryCaseStore(), checkpointer, read_text_file)
