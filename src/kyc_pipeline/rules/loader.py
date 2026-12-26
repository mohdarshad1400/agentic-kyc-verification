"""Load rules from a JSON file.

The file is the source of truth: rules are reviewed in a pull request like code, and
the index is rebuilt from the file. Nobody edits rules in the index directly.
"""

import json
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from kyc_pipeline.rules.models import ComplianceRule

_RULES = TypeAdapter(list[ComplianceRule])


class RuleFileError(ValueError):
    pass


def load_rules(path: Path) -> list[ComplianceRule]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuleFileError(f"cannot read {path}: {exc}") from exc

    try:
        rules = _RULES.validate_python(raw)
    except ValidationError as exc:
        raise RuleFileError(f"invalid rules in {path}:\n{exc}") from exc

    seen: set[str] = set()
    duplicates = sorted({r.rule_id for r in rules if r.rule_id in seen or seen.add(r.rule_id)})
    if duplicates:
        raise RuleFileError(f"duplicate rule ids in {path}: {', '.join(duplicates)}")
    return rules
