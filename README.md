# Agentic KYC & Document Verification

A multi-agent system that checks KYC documents (identity proof, address proof and customer
onboarding forms). Four LangGraph agents classify each document, extract its fields, validate
them against KYC and compliance rules, and either auto-approve the case or send it to a human
reviewer.

> **Note:** This is my personal re-implementation of a system I built at Oranix Technologies.
> The original code is proprietary, so this version is written from scratch. It uses
> synthetic sample documents only; no real identity documents are used or stored.

**Status:** 🚧 In progress: setup, document schemas and OCR done; agents coming next.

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

## Documents

Three document types, each with a Pydantic schema of the fields the extraction agent fills:

| Document type | Required fields |
|---|---|
| Identity proof (passport, PAN, Aadhaar, voter ID, driving licence) | full name, date of birth, ID number |
| Address proof (utility bill, bank statement, rent agreement) | full name, address, postal code |
| Customer onboarding form | full name, date of birth, address, declared ID number, signature |

- **All fields are optional in the schema.** The extractor fills what it can read, and
  `missing_fields()` lists the gaps. An incomplete document goes to human review instead of
  failing.
- **Cleaning rules are written once** as Annotated types and reused: dates in the formats seen
  on Indian documents (`12/03/1990`, `12 Mar 1990`, day first), names in one consistent case,
  ID numbers without spaces or dashes. This is what lets the validator compare the name on an ID
  card with the name on a form.
- **OCR with Document Intelligence** (prebuilt-layout, markdown output). The mean word confidence
  is kept, so a blurry scan can be sent to a person instead of trusting its fields.

**Privacy.** ID numbers are logged only in masked form (last four characters), OCR text never
goes to the logs, and the repo uses synthetic documents only.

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
├── documents/    # document types, field schemas, OCR
└── config.py     # typed settings, grouped per Azure service
tests/
data/             # local synthetic documents (git-ignored)
```
