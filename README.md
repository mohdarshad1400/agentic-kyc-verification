# Agentic KYC & Document Verification

A multi-agent system that checks KYC documents (identity proof, address proof and customer
onboarding forms). Four LangGraph agents classify each document, extract its fields, validate
them against KYC and compliance rules, and either auto-approve the case or send it to a human
reviewer.

> **Note:** This is my personal re-implementation of a system I built at Oranix Technologies.
> The original code is proprietary, so this version is written from scratch. It uses
> synthetic sample documents only; no real identity documents are used or stored.

**Status:** 🚧 In progress: project setup done; document schemas and agents coming next.

## Planned architecture

```mermaid
flowchart LR
    D[Scanned document] --> OCR[Azure Document Intelligence<br/>OCR]
    OCR --> C[Classification Agent]
    C --> E[Extraction Agent<br/>Pydantic schemas]
    E --> V[Validation Agent<br/>RAG over KYC rules]
    V --> R{Routing Agent}
    R -- valid --> A[Auto-approve]
    R -- incomplete or mismatched --> H[Human review]
```

## Tech stack

Python · LangGraph · LangChain · Azure OpenAI · Azure AI Search · Azure Document Intelligence ·
Pydantic · FastAPI · PostgreSQL · Docker

## Running locally

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -q
uvicorn kyc_pipeline.api.main:app --reload
```

**Linux / macOS**

```bash
make install
make test
make run
```

## Project layout

```
src/kyc_pipeline/
├── api/          # FastAPI app and routes
├── core/         # logging and shared utilities
└── config.py     # typed settings, grouped per Azure service
tests/
```
