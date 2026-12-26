"""Extraction agent: reads the fields of each classified document into its schema.

The model returns plain (field name, value) pairs copied from the text. The code then
does three checks on every pair before it is kept:

1. The field name must belong to this document's schema. Other names are ignored.
2. The value must appear in the OCR text. A value the model made up is dropped.
3. The value must pass the schema's cleaning rules (date formats, ID format).

A dropped field is recorded in `extraction_issues` and shows up in `missing_fields()`,
so the case goes to a human instead of moving on with a wrong value.

Limit: check 2 catches made-up values, not a real value put in the wrong field (for
example the issue date returned as the date of birth). The validation agent compares
documents with each other, which catches some of those.
"""

import logging
import re
from typing import Literal, Protocol, get_args, get_origin

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, ValidationError

from kyc_pipeline.agents.prompts import EXTRACTION_SYSTEM, EXTRACTION_USER
from kyc_pipeline.agents.state import CaseDocument, KYCState
from kyc_pipeline.documents.models import SCHEMAS, KYCFields

logger = logging.getLogger(__name__)

# Fields are spread over the whole document, so we send much more than the classifier
# does, but still cap it so one huge statement cannot blow up the cost.
MAX_CHARS = 12000

# These are the model's judgement (a category or yes/no), not text copied from the
# document, so they are checked against the allowed values only, not against the text.
JUDGEMENT_FIELDS = {"id_type", "document_kind", "signature_present"}


class ExtractedField(BaseModel):
    name: str
    value: str


class ExtractionOutput(BaseModel):
    fields: list[ExtractedField]


class StructuredLLM(Protocol):
    def invoke(self, messages: list[BaseMessage]) -> ExtractionOutput: ...


def _letters_and_digits(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def value_in_text(value: str, text: str) -> bool:
    """True if the value appears in the text, ignoring case, spaces and punctuation.

    So 'ABCDE 1234-F' matches 'abcde1234f', and an address split over two lines still
    matches. Values shorter than two characters are too easy to match by chance.
    """
    needle = _letters_and_digits(value)
    return len(needle) >= 2 and needle in _letters_and_digits(text)


def describe_fields(schema: type[KYCFields]) -> str:
    """One line per field for the prompt, with the allowed values where there is a fixed list."""
    lines = []
    for name, info in schema.model_fields.items():
        line = f"- {name}"
        if get_origin(info.annotation) is Literal:
            line += f" (one of: {', '.join(get_args(info.annotation))})"
        elif info.annotation in (bool, bool | None):
            line += " (true or false)"
        elif info.description:
            line += f" ({info.description})"
        lines.append(line)
    return "\n".join(lines)


class ExtractionAgent:
    def __init__(self, llm: StructuredLLM, max_chars: int = MAX_CHARS) -> None:
        self._llm = llm
        self._max_chars = max_chars

    @classmethod
    def from_chat_model(cls, chat_model: BaseChatModel) -> "ExtractionAgent":
        # function_calling works with any schema; strict JSON schema mode is pickier
        # about optional fields.
        return cls(chat_model.with_structured_output(ExtractionOutput, method="function_calling"))

    def __call__(self, state: KYCState) -> dict:
        documents = [self.extract(doc) for doc in state.get("documents", [])]
        return {"documents": documents}

    def extract(self, doc: CaseDocument) -> CaseDocument:
        schema = SCHEMAS.get(doc.doc_type)
        if schema is None:
            # Unknown documents go to a person; there is no schema to fill.
            return doc

        text = doc.ocr.text.strip()[: self._max_chars]
        try:
            output = self._llm.invoke(self._build_messages(doc, schema, text))
        except Exception:
            logger.exception("extraction failed", extra={"extra_fields": {"doc": doc.doc_id}})
            return doc.model_copy(
                update={"fields": schema(), "extraction_issues": ["extractor unavailable"]}
            )

        values, issues = self._check(output.fields, schema, text)
        fields = schema.model_validate(values)

        logger.info(
            "fields extracted",
            extra={
                "extra_fields": {
                    "doc": doc.doc_id,
                    "kept": sorted(values),
                    "missing": fields.missing_fields(),
                    "issues": len(issues),
                }
            },
        )
        return doc.model_copy(update={"fields": fields, "extraction_issues": issues})

    @staticmethod
    def _check(
        pairs: list[ExtractedField], schema: type[KYCFields], text: str
    ) -> tuple[dict, list[str]]:
        values: dict = {}
        issues: list[str] = []
        for pair in pairs:
            name, raw = pair.name.strip(), pair.value.strip()
            if name not in schema.model_fields or name in values or not raw:
                continue
            if name not in JUDGEMENT_FIELDS and not value_in_text(raw, text):
                issues.append(f"{name}: value not found in the document text")
                continue
            try:
                # Validate one field at a time, so one bad date does not drop the others.
                values[name] = getattr(schema.model_validate({name: raw}), name)
            except ValidationError:
                issues.append(f"{name}: value could not be read in the expected format")
        return values, issues

    @staticmethod
    def _build_messages(doc: CaseDocument, schema: type[KYCFields], text: str) -> list[BaseMessage]:
        system = EXTRACTION_SYSTEM.format(
            doc_type=doc.doc_type.value, field_list=describe_fields(schema)
        )
        return [
            SystemMessage(content=system),
            HumanMessage(content=EXTRACTION_USER.format(text=text)),
        ]
