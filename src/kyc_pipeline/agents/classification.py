"""Classification agent: decides what kind of document each file is.

We do not trust a confidence number from the model. Instead the model must quote the
words that made it decide, and we check that the quote really appears in the OCR text.
If it does not, the model may be guessing, so the document becomes UNKNOWN and goes to
a human. The same happens when the text is empty or the model call fails.
"""

import logging
from typing import Literal, Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from kyc_pipeline.agents.prompts import CLASSIFICATION_SYSTEM, CLASSIFICATION_USER
from kyc_pipeline.agents.state import CaseDocument, KYCState
from kyc_pipeline.documents.models import DocumentType

logger = logging.getLogger(__name__)

# The document type is clear from the first part of the text (title, header), so we send
# only that. It keeps the call cheap even for a multi-page bank statement.
MAX_CHARS = 4000
MIN_TEXT_CHARS = 20


class ClassificationOutput(BaseModel):
    document_type: Literal["identity_proof", "address_proof", "onboarding_form", "unknown"]
    evidence: str = Field(description="Short phrase copied exactly from the text")


class StructuredLLM(Protocol):
    def invoke(self, messages: list[BaseMessage]) -> ClassificationOutput: ...


def _normalize(text: str) -> str:
    return " ".join(text.lower().split())


def evidence_in_text(evidence: str, text: str) -> bool:
    """True if the quoted evidence appears in the text, ignoring case and spacing."""
    quote = _normalize(evidence)
    return len(quote) >= 3 and quote in _normalize(text)


class ClassificationAgent:
    def __init__(self, llm: StructuredLLM, max_chars: int = MAX_CHARS) -> None:
        self._llm = llm
        self._max_chars = max_chars

    @classmethod
    def from_chat_model(cls, chat_model: BaseChatModel) -> "ClassificationAgent":
        return cls(chat_model.with_structured_output(ClassificationOutput))

    def __call__(self, state: KYCState) -> dict:
        documents = [self.classify(doc) for doc in state.get("documents", [])]
        return {"documents": documents}

    def classify(self, doc: CaseDocument) -> CaseDocument:
        text = doc.ocr.text.strip()
        if len(text) < MIN_TEXT_CHARS:
            return self._unknown(doc, "Too little text to classify")

        snippet = text[: self._max_chars]
        try:
            result = self._llm.invoke(self._build_messages(snippet))
        except Exception:
            logger.exception("classification failed", extra={"extra_fields": {"doc": doc.doc_id}})
            return self._unknown(doc, "Classifier unavailable")

        doc_type = DocumentType(result.document_type)
        if doc_type != DocumentType.UNKNOWN and not evidence_in_text(result.evidence, snippet):
            logger.warning(
                "classification evidence not found in text",
                extra={"extra_fields": {"doc": doc.doc_id, "claimed": doc_type.value}},
            )
            return self._unknown(
                doc, f"Model said {doc_type.value} but its evidence is not in the text"
            )

        logger.info(
            "document classified",
            extra={"extra_fields": {"doc": doc.doc_id, "type": doc_type.value}},
        )
        return doc.model_copy(
            update={"doc_type": doc_type, "classification_reason": f'Found "{result.evidence}"'}
        )

    @staticmethod
    def _build_messages(text: str) -> list[BaseMessage]:
        return [
            SystemMessage(content=CLASSIFICATION_SYSTEM),
            HumanMessage(content=CLASSIFICATION_USER.format(text=text)),
        ]

    @staticmethod
    def _unknown(doc: CaseDocument, reason: str) -> CaseDocument:
        return doc.model_copy(
            update={"doc_type": DocumentType.UNKNOWN, "classification_reason": reason}
        )
