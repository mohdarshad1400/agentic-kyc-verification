# Changelog

## v1.0.0

First complete version.

- Project setup: typed settings, JSON logging, FastAPI `/health`, Docker, CI (#1)
- Document schemas for identity proof, address proof and onboarding form, with shared cleaning
  rules, and OCR with Azure Document Intelligence (#2)
- Classification agent that must quote evidence found in the OCR text (#3)
- Extraction agent that keeps only values found in the text and validates fields one at a time (#4)
- Compliance rules: sample policy, Azure AI Search index, hybrid search filtered by document type,
  ingestion that removes deleted rules only after a successful upload (#5)
- Validation agent: code checks for rules with an exact answer, model review (review-only) for
  rules that need judgement (#6)
- Routing agent, human review with LangGraph `interrupt()`, and the case graph (#7)
- Tests: test helpers renamed to `Mock*` names (#8)
- REST API, Postgres case records and checkpoints, read-only MCP tools, Postgres integration
  tests in CI (#9)
