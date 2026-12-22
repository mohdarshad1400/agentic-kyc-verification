"""A compliance rule and how it is stored in the search index.

Rules are short (a few sentences), so each rule is one search document. There is no
chunking: splitting a rule would separate a condition from its exception.
"""

from pydantic import BaseModel, Field, field_validator

from kyc_pipeline.documents.models import DocumentType


class ComplianceRule(BaseModel):
    rule_id: str = Field(pattern=r"^[A-Z]{2,4}-[A-Z]{2,4}-\d{3}$", examples=["KYC-ADR-001"])
    title: str = Field(min_length=3)
    text: str = Field(min_length=10)
    # Which document types the rule is about. Used as a filter at search time, so the
    # validation agent checking an address proof only sees address proof rules.
    applies_to: list[DocumentType] = Field(min_length=1)
    category: str = "general"
    source: str = Field(description="Where the rule comes from, e.g. a policy document name")

    @field_validator("applies_to")
    @classmethod
    def no_unknown(cls, value: list[DocumentType]) -> list[DocumentType]:
        if DocumentType.UNKNOWN in value:
            raise ValueError("a rule cannot apply to unknown documents")
        return value

    def embedding_text(self) -> str:
        """The title carries the main idea, so it is embedded together with the text."""
        return f"{self.title}\n{self.text}"

    def to_search_document(self, vector: list[float]) -> dict:
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "text": self.text,
            "applies_to": [t.value for t in self.applies_to],
            "category": self.category,
            "source": self.source,
            "text_vector": vector,
        }


class RuleHit(BaseModel):
    """One search result, with both scores kept for logging and tuning."""

    rule_id: str
    title: str
    text: str
    source: str
    # RRF score from the hybrid query (small numbers, only useful for ordering)
    score: float
    # Semantic ranker score, 0 to 4; None if the semantic ranker did not run
    reranker_score: float | None = None
