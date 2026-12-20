# Agentic KYC & Document Verification

A multi-agent system that checks KYC documents (identity proof, address proof and customer
onboarding forms). Four LangGraph agents classify each document, extract its fields, validate
them against KYC and compliance rules, and either auto-approve the case or send it to a human
reviewer.

> **Note:** This is my personal re-implementation of a system I built at Oranix Technologies.
> The original code is proprietary, so this version is written from scratch. It uses
> synthetic sample documents only; no real identity documents are used or stored.

**Status:** 🚧 In progress: setup, document schemas, OCR and classification done; extraction, validation and routing coming next.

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

## Agents

**Classification agent.** Decides whether each document is an identity proof, an address proof,
an onboarding form, or unknown. The model does not give a confidence number, because a number
it makes up cannot be checked. Instead it must quote the words that made it decide (for example
"Electricity Bill"), and the code checks that the quote really appears in the OCR text. If it
does not, the document becomes unknown and goes to a person. Empty text and model failures also
give unknown, so nothing is guessed. Only the start of each document is sent, because the title
and header are enough to tell the type, which keeps long bank statements cheap.

| OCR text starts with | Model says | Evidence in text? | Result |
|---|---|---|---|
| "Electricity Bill for November ..." | address_proof, "Electricity Bill" | ✅ | address_proof |
| "Electricity Bill for November ..." | identity_proof, "Passport of India" | ❌ | unknown → human review |
| "blurry" (too little text) | not called | | unknown → human review |

*Illustrative examples with synthetic text.*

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
├── agents/       # case state and agents
├── api/          # FastAPI app and routes
├── core/         # logging, LLM factory
├── documents/    # document types, field schemas, OCR
└── config.py     # typed settings, grouped per Azure service
tests/
data/             # local synthetic documents (git-ignored)
```
