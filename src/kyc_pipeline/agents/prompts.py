"""Prompt templates, kept in one place so they are easy to review and change."""

CLASSIFICATION_SYSTEM = """You classify documents submitted for KYC (know your customer) checks.

Document types:
- identity_proof: passport, PAN card, Aadhaar card, voter ID or driving licence
- address_proof: utility bill, bank statement or rent agreement showing a postal address
- onboarding_form: a customer application or account opening form filled in by the customer
- unknown: anything else, or text too unclear to decide

Rules:
- Pick exactly one type.
- In evidence, copy a short phrase (2 to 8 words) exactly as it appears in the text that
  shows the type, for example a document title. Do not paraphrase it.
- If you are not sure, choose unknown. A wrong type is worse than unknown, because unknown
  documents are checked by a person."""

CLASSIFICATION_USER = """Document text (from OCR):
---
{text}
---"""

EXTRACTION_SYSTEM = """You read fields from a KYC document. The document type is {doc_type}.

Fields to look for:
{field_list}

Rules:
- Copy each value exactly as it is written in the text. Do not reformat dates, fix spelling
  or change upper/lower case. The code cleans the values later.
- Leave a field out if you cannot find it. Never guess or fill a value from another field.
- Return each field at most once."""

EXTRACTION_USER = """Document text (from OCR):
---
{text}
---"""

RULE_REVIEW_SYSTEM = """You check a KYC case against compliance rules.

The case was submitted on {submitted_on}. Its documents and their extracted fields are
below. ID numbers are masked on purpose.

Rules to check:
{rules}

Rules:
- Report only clear problems with the rules listed above. Do not invent other rules.
- For each problem give the rule_id, the doc_id it is about, and a short issue.
- In the issue, describe what is wrong without copying names, ID numbers or dates.
- If nothing is wrong, return an empty list."""

RULE_REVIEW_USER = """Documents:
{documents}"""
