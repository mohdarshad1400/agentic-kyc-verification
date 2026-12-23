"""What the validation step reports."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel


class Severity(StrEnum):
    # The case breaks a rule that has a clear answer (expired ID, unsigned form).
    FAIL = "fail"
    # A person has to look (mismatch that may be an OCR error, missing field, model concern).
    REVIEW = "review"


class Finding(BaseModel):
    """One problem in a case.

    The message never contains field values (names, ID numbers, dates), only what is
    wrong, so findings can be logged and stored safely. The reviewer sees the values in
    the documents themselves.
    """

    rule_id: str | None
    severity: Severity
    message: str
    doc_ids: list[str] = []
    # "check" = deterministic code, "llm" = model review against retrieved rules
    source: Literal["check", "llm"] = "check"
