"""MCP server: KYC tools for AI assistants (for example a reviewer's assistant in an IDE
or chat app).

All tools are read-only on purpose: look up a case, list the review queue, search the
compliance rules. There is no tool to approve or reject a case. The human review step
exists so that a person makes that decision; letting an AI agent call "approve" through
MCP would remove the human from human-in-the-loop.

Run it over stdio (how desktop MCP clients start local servers):

    python -m kyc_pipeline.mcp_server
"""

from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from kyc_pipeline.cases.service import CaseNotFoundError, CaseService
from kyc_pipeline.documents.models import DocumentType
from kyc_pipeline.rules.search import RuleSearch

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)

DocTypeName = Literal["identity_proof", "address_proof", "onboarding_form"]


def build_server(service: CaseService, rule_search: RuleSearch) -> MCPServer:
    server = MCPServer(
        name="kyc-verification",
        instructions=(
            "Read-only tools for KYC cases. Use them to explain why a case is waiting for "
            "review and which policy rules apply. Decisions are made by human reviewers."
        ),
    )

    @server.tool(annotations=READ_ONLY)
    def get_case(case_id: str) -> dict:
        """Status, findings and decision of one KYC case. Findings say what is wrong
        (with the rule ID) but never contain names, ID numbers or dates."""
        try:
            return service.get_case(case_id).model_dump(mode="json")
        except CaseNotFoundError:
            return {"error": f"case {case_id} not found"}

    @server.tool(annotations=READ_ONLY)
    def list_review_queue(limit: int = 20) -> list[dict]:
        """Cases waiting for a human reviewer, oldest first."""
        limit = max(1, min(limit, 100))
        return [
            {
                "case_id": r.case_id,
                "submitted_on": r.submitted_on.isoformat(),
                "rule_ids": r.rule_ids,
            }
            for r in service.review_queue(limit)
        ]

    @server.tool(annotations=READ_ONLY)
    def search_kyc_rules(
        query: str, document_type: DocTypeName | None = None, top: int = 5
    ) -> list[dict]:
        """Search the KYC policy (hybrid keyword + vector search with semantic
        reranking). Optionally limit it to rules for one document type."""
        doc_type = DocumentType(document_type) if document_type else None
        hits = rule_search.search(query, doc_type=doc_type, top=max(1, min(top, 10)))
        return [
            {"rule_id": h.rule_id, "title": h.title, "text": h.text, "source": h.source}
            for h in hits
        ]

    return server


def main() -> None:
    from kyc_pipeline.cases.factory import build_case_service, build_rule_search
    from kyc_pipeline.config import get_settings

    settings = get_settings()
    build_server(build_case_service(settings), build_rule_search(settings)).run("stdio")


if __name__ == "__main__":
    main()
