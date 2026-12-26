# Agentic KYC & Document Verification

A multi-agent system that checks KYC documents (identity proof, address proof and customer
onboarding forms). Four LangGraph agents classify each document, extract its fields, validate
them against KYC and compliance rules, and then approve the case, reject it, or pause it for a
human reviewer.

> **Note:** This is my personal re-implementation of a system I built at Oranix Technologies.
> The original code is proprietary, so this version is written from scratch. It uses
> synthetic sample documents only; no real identity documents are used or stored.

**Status:** v1.0.0. Tested with mocked LLM and Azure clients (170 tests, including Postgres
integration tests in CI). Not yet run end to end against live Azure services; see
[Known limitations](#known-limitations).

## Architecture

```mermaid
flowchart LR
    D[Scanned documents] --> OCR[Azure Document Intelligence<br/>OCR]
    OCR --> C[Classification Agent]
    C --> E[Extraction Agent<br/>Pydantic schemas]
    E --> V[Validation Agent<br/>code checks + rule search]
    V --> R{Routing Agent}
    R -- no findings --> A[Approved]
    R -- only failed rules --> X[Rejected]
    R -- needs a person --> H[Human review<br/>graph pauses]
    H --> F[Final decision]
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
goes to the logs, and the repo uses synthetic documents only. Uploaded files are written to a
temporary folder that is deleted after OCR. The case checkpoint (which holds OCR text and
fields) is deleted when the case closes; only the summary row without field values is kept.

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

**Extraction agent.** Fills the schema for each classified document. The model returns
(field, value) pairs copied from the text, and the code checks every pair before keeping it:

1. The field must belong to that document's schema. Other names are ignored.
2. The value must appear in the OCR text (ignoring case, spaces and punctuation). A value the
   model made up is dropped.
3. The value must pass the schema's cleaning rules. Fields are checked one at a time, so one
   unreadable date does not throw away the name and ID number.

A dropped field is listed in `extraction_issues` (field name and reason, never the value) and
shows up as missing, so the case goes to human review. Unknown documents are skipped, and a
failed model call leaves the fields empty instead of stopping the case.

| Field | Model returns | In text? | Result |
|---|---|---|---|
| full_name | "TEST USER" | ✅ | `Test User` |
| id_number | "ZZZZZ9999Z" | ❌ | dropped → missing |
| date_of_birth | "1st Jan 1990" | ✅ | unreadable format → missing |

*Illustrative examples with synthetic text.*

The text check catches made-up values, not a real value put in the wrong field (for example the
issue date returned as the date of birth). The validation agent, which compares documents with
each other, is where some of those get caught.

**Validation agent.** Checks the case against the KYC policy, with a clear split of who decides:

- **Code checks every rule with an exact answer:** expired ID, age under 18, PAN and Aadhaar
  format, address proof older than 3 months, unsigned form, missing fields, low OCR confidence,
  and whether name, date of birth and ID number match across documents. Only these checks can
  **fail** a case. Dates are measured from the case's submission date, not today, so re-running
  an old case gives the same result.
- **The model reviews the rules that need judgement**, for example "is this an accepted kind of
  address proof?". Those rules are found with hybrid search on the rules index, filtered by
  document type and leaving out the rules code already checks.
- **The model can only send a case to review.** It cannot fail a case or clear a problem the code
  found. Its finding is kept only if it cites a rule that was actually retrieved and a document
  that is in the case. It sees the extracted fields with ID numbers masked, never the OCR text.
- If the rule search or the model fails, the case gets a review finding instead of passing
  quietly.

| Case | Finding | Who decides | Severity |
|---|---|---|---|
| ID card expiry date before submission | KYC-ID-002 | code | fail |
| Name on bill "Other Person", on ID "Test User" | KYC-ADR-003 | code | review |
| Bill from a mobile phone company | KYC-ADR-002 | model | review |
| Model cites a rule that was not retrieved | dropped | code | — |

*Illustrative examples with synthetic data.*

Findings never contain field values (names, ID numbers, dates), only what is wrong, so they are
safe to log and store.

**Routing agent.** Plain code, no model call, so the same findings always give the same decision:
no findings → approved; only failed rules → rejected (the customer is asked for valid documents);
any review finding → a person decides. Review wins over fail because a failed rule can rest on a
misread value: an "expired" ID read from a blurry scan should be checked before rejecting.

**Human review.** The case graph pauses with LangGraph's `interrupt()`, and the checkpointer saves
the case state under the case ID, so a case can wait for a reviewer across server restarts. The
reviewer sees the findings and document list (no field values) and answers with
`approved`/`rejected`, their name and a note. Approving a case with a failed rule needs a note
for the audit trail. A bad answer does not fail the run; the node asks again with the error, and
the case stays paused.

## Case graph

```
START → classify → extract → validate → route ─┬─ approved / rejected ──→ finalize → END
                                               └─ needs review → human_review ─┘
```

A fixed pipeline, not a supervisor: every case needs the same steps in the same order, so there
is nothing for a model to plan. The only branch is after routing. Classes loaded back from a
checkpoint are limited to an allow-list of the project's own models.

## Compliance rules

The validation agent checks documents against KYC rules, which live in an Azure AI Search index.
`sample_rules/kyc_rules.json` is a **sample policy written for this repo** (not a regulator's
text); a real deployment would load its own approved policy in the same format.

- **One rule = one search document.** Rules are a few sentences long, so there is no chunking.
  Splitting a rule could separate a condition from its exception.
- **Hybrid search.** One query runs keyword (BM25) and vector search together, Azure merges them
  with Reciprocal Rank Fusion, and the semantic ranker re-scores the top 50. Keyword search finds
  exact terms like "PAN"; vector search finds "dated within the last 3 months" for the question
  "how old can a utility bill be".
- **Filtered by document type.** Each rule lists the document types it applies to, so a search
  for an address proof only returns address proof rules.
- **The file is the source of truth.** Rules are reviewed in a pull request like code. Ingestion
  validates the whole file first (a broken file changes nothing), uploads, and only then deletes
  rules that were removed from the file, so a failed run never leaves the index empty.

```bash
python -m kyc_pipeline.rules sample_rules/kyc_rules.json
```

## API

| Method | Path | What it does |
|---|---|---|
| `POST` | `/cases` | Upload 1–10 documents (PDF/PNG/JPG/TIFF). Runs OCR and the case graph, returns the case |
| `GET` | `/cases/{case_id}` | Status, findings (rule IDs, no values) and who decided |
| `GET` | `/reviews` | Cases waiting for a person, oldest first |
| `POST` | `/cases/{case_id}/review` | Reviewer's answer: `{"reviewer", "decision": "approved" \| "rejected", "note"}` |

- **Case states:** `processing` → `approved` / `rejected` by the system, or `needs_review` →
  `reviewing` → `approved` / `rejected` by a person, or `failed` if a service crashed.
- **Two reviewers at once:** the review endpoint first moves the case from `needs_review` to
  `reviewing` with one conditional `UPDATE`. Only one request can win; the other gets `409`.
- **Invalid answer** (for example approving a failed rule without a note) returns `422`, and the
  case stays in the queue.
- **Postgres holds two things:** a `kyc_cases` table with one summary row per case, and the
  LangGraph checkpoints, so a paused case survives a server restart (tested against a real
  Postgres in CI).
- **No authentication in this rebuild.** In a real deployment the routes sit behind the company
  login, and the reviewer name comes from the signed-in user, not from the request body.

## MCP tools

`python -m kyc_pipeline.mcp_server` starts an MCP server over stdio, so an AI assistant can look
up KYC cases and policy:

| Tool | Returns |
|---|---|
| `get_case` | Status, findings and decision of one case |
| `list_review_queue` | Cases waiting for a reviewer |
| `search_kyc_rules` | Policy rules from hybrid search, optionally for one document type |

**All tools are read-only, and there is no approve or reject tool.** The human review step
exists so that a person makes the decision; an "approve" tool would let an AI agent skip that.

Example client config:

```json
{
  "mcpServers": {
    "kyc": { "command": "python", "args": ["-m", "kyc_pipeline.mcp_server"] }
  }
}
```

## Known limitations

- **Not run against live Azure.** The agents, rule search and OCR are tested with mocked clients
  and synthetic text. There are no accuracy numbers in this repo because none have been measured
  on this rebuild.
- **Thresholds are starting values.** The OCR confidence cut-off (0.80) and the rules per
  document type (5) are not tuned; they should be set from real scans and reviewer decisions.
- **No authentication.** The API trusts the reviewer name in the request body. A real deployment
  puts it behind the company login.
- **Sample policy.** `sample_rules/kyc_rules.json` was written for this repo to show the
  pipeline. It is not a regulator's text.
- **One document of each type** is compared across documents; extra documents of the same type
  are checked on their own but not cross-matched.

## Tech stack

Python · LangGraph · LangChain · Azure OpenAI · Azure AI Search · Azure Document Intelligence ·
Pydantic · FastAPI · PostgreSQL · MCP · Docker

## Running locally

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -q
uvicorn kyc_pipeline.api.main:app --reload
```

Postgres tests are skipped unless `TEST_DATABASE_URL` is set; CI sets it and runs them against
a Postgres 16 service. The full stack (API + Postgres) runs with `docker compose up --build`
after copying `.env.example` to `.env` and filling in the Azure values.

**Linux / macOS**

```bash
make install
make test
make run
```

## Project layout

```
src/kyc_pipeline/
├── agents/       # case state, the four agents, human review, case graph
├── api/          # FastAPI app, case and review routes
├── cases/        # case records (Postgres), case service, wiring of the real services
├── core/         # logging, LLM factory
├── documents/    # document types, field schemas, OCR
├── rules/        # compliance rules: loading, Azure AI Search index, hybrid search
├── validation/   # deterministic rule checks and findings
├── mcp_server.py # read-only MCP tools
└── config.py     # typed settings, grouped per Azure service
tests/
sample_rules/     # sample KYC policy used to demo rule search
data/             # local synthetic documents (git-ignored)
```
