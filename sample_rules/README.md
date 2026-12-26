# Sample KYC rules

`kyc_rules.json` is a **sample policy written for this repo** to show how the pipeline works.
It is not taken from any regulator's text and is not legal advice. A real deployment would load
its own institution's approved KYC policy in the same format.

Each rule has:

| Field | Meaning |
|---|---|
| `rule_id` | Stable ID such as `KYC-ADR-001`. Used as the search key, so re-ingesting updates the rule in place |
| `title`, `text` | The rule itself. Both are searched and embedded |
| `applies_to` | Document types the rule is about. Used as a search filter |
| `category` | Free label (format, validity, cross_document ...) |
| `source` | Where the rule comes from |

Load the rules into Azure AI Search (needs Azure credentials in `.env`):

```bash
python -m kyc_pipeline.rules sample_rules/kyc_rules.json
```

The file is the source of truth. Rules removed from the file are deleted from the index on the
next run.
