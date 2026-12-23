"""Validation agent: checks a case against the KYC policy.

Two parts, with a clear split of who decides what:

1. Code checks every rule that has an exact answer (dates, age, ID formats, matching
   values across documents). These can FAIL a case.
2. The model reviews the remaining rules, which need judgement (for example "is this an
   accepted kind of address proof?"). Those rules are found with hybrid search over the
   rules index, filtered by document type, leaving out the rules code already checks.

The model can only add REVIEW findings, which send the case to a person. It can never
fail a case on its own and never clear a problem the code found. A finding is kept only
if it cites a rule that was actually retrieved and a document that is in the case. The
model sees the extracted fields with ID numbers masked, not the OCR text.
"""

import json
import logging
from typing import Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from kyc_pipeline.agents.prompts import RULE_REVIEW_SYSTEM, RULE_REVIEW_USER
from kyc_pipeline.agents.state import CaseDocument, KYCState
from kyc_pipeline.documents.models import DocumentType, mask
from kyc_pipeline.rules.models import RuleHit
from kyc_pipeline.validation.checks import CODE_CHECKED_RULES, run_checks
from kyc_pipeline.validation.models import Finding, Severity

logger = logging.getLogger(__name__)

RULES_PER_DOCUMENT_TYPE = 5
MASKED_FIELDS = ("id_number", "declared_id_number")


class ReviewIssue(BaseModel):
    rule_id: str
    doc_id: str
    issue: str = Field(description="What is wrong, without names, ID numbers or dates")


class RuleReviewOutput(BaseModel):
    issues: list[ReviewIssue]


class RuleFinder(Protocol):
    def search(
        self,
        query: str,
        doc_type: DocumentType | None = None,
        top: int = 5,
        exclude_ids: frozenset[str] = frozenset(),
    ) -> list[RuleHit]: ...


class StructuredLLM(Protocol):
    def invoke(self, messages: list[BaseMessage]) -> RuleReviewOutput: ...


def masked_fields(doc: CaseDocument) -> dict:
    data = doc.fields.model_dump(mode="json")
    for name in MASKED_FIELDS:
        if data.get(name):
            data[name] = mask(data[name])
    return data


def rule_query(doc: CaseDocument) -> str:
    """Search text for a document: its type plus its kind, e.g. 'address proof utility bill'."""
    kind = getattr(doc.fields, "document_kind", None) or getattr(doc.fields, "id_type", None)
    words = [doc.doc_type.value.replace("_", " ")]
    if kind and kind != "other":
        words.append(kind.replace("_", " "))
    return " ".join(words) + " requirements"


class ValidationAgent:
    def __init__(
        self,
        rule_search: RuleFinder,
        llm: StructuredLLM,
        rules_per_type: int = RULES_PER_DOCUMENT_TYPE,
    ) -> None:
        self._rule_search = rule_search
        self._llm = llm
        self._rules_per_type = rules_per_type

    @classmethod
    def from_chat_model(
        cls, rule_search: RuleFinder, chat_model: BaseChatModel
    ) -> "ValidationAgent":
        return cls(rule_search, chat_model.with_structured_output(RuleReviewOutput))

    def __call__(self, state: KYCState) -> dict:
        documents = state.get("documents", [])
        submitted_on = state["submitted_on"]

        findings = run_checks(documents, submitted_on)
        findings += self.review_rules(documents, submitted_on)

        logger.info(
            "case validated",
            extra={
                "extra_fields": {
                    "case": state.get("case_id"),
                    "fail": sorted({f.rule_id for f in findings if f.severity == Severity.FAIL}),
                    "review": sorted(
                        {f.rule_id or "-" for f in findings if f.severity == Severity.REVIEW}
                    ),
                }
            },
        )
        return {"findings": findings}

    def review_rules(self, documents: list[CaseDocument], submitted_on) -> list[Finding]:
        docs = [d for d in documents if d.fields is not None]
        if not docs:
            return []
        try:
            rules = self._retrieve_rules(docs)
            if not rules:
                return []
            output = self._llm.invoke(self._build_messages(docs, rules, submitted_on))
        except Exception:
            logger.exception("rule review failed")
            return [
                Finding(
                    rule_id=None,
                    severity=Severity.REVIEW,
                    message="Model rule review failed; check the remaining policy rules by hand",
                    source="llm",
                )
            ]
        return self._accept(output.issues, rules, {d.doc_id for d in docs})

    def _retrieve_rules(self, docs: list[CaseDocument]) -> dict[str, RuleHit]:
        rules: dict[str, RuleHit] = {}
        for doc in docs:
            hits = self._rule_search.search(
                rule_query(doc),
                doc_type=doc.doc_type,
                top=self._rules_per_type,
                exclude_ids=CODE_CHECKED_RULES,
            )
            for hit in hits:
                rules.setdefault(hit.rule_id, hit)
        return rules

    @staticmethod
    def _accept(
        issues: list[ReviewIssue], rules: dict[str, RuleHit], doc_ids: set[str]
    ) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[tuple[str, str]] = set()
        dropped = 0
        for item in issues:
            key = (item.rule_id, item.doc_id)
            if item.rule_id not in rules or item.doc_id not in doc_ids or not item.issue.strip():
                dropped += 1
                continue
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                Finding(
                    rule_id=item.rule_id,
                    severity=Severity.REVIEW,
                    message=item.issue.strip()[:300],
                    doc_ids=[item.doc_id],
                    source="llm",
                )
            )
        if dropped:
            logger.warning(
                "rule review findings dropped",
                extra={"extra_fields": {"dropped": dropped, "reason": "unknown rule or document"}},
            )
        return findings

    @staticmethod
    def _build_messages(
        docs: list[CaseDocument], rules: dict[str, RuleHit], submitted_on
    ) -> list[BaseMessage]:
        rule_text = "\n".join(f"- {r.rule_id}: {r.title}. {r.text}" for r in rules.values())
        doc_text = "\n".join(
            json.dumps(
                {"doc_id": d.doc_id, "doc_type": d.doc_type.value, "fields": masked_fields(d)},
                ensure_ascii=False,
            )
            for d in docs
        )
        system = RULE_REVIEW_SYSTEM.format(submitted_on=submitted_on.isoformat(), rules=rule_text)
        return [
            SystemMessage(content=system),
            HumanMessage(content=RULE_REVIEW_USER.format(documents=doc_text)),
        ]
