"""Command line: python -m kyc_pipeline.rules sample_rules/kyc_rules.json"""

import argparse
import sys
from pathlib import Path

from kyc_pipeline.config import get_settings
from kyc_pipeline.core.logging import configure_logging
from kyc_pipeline.rules.embedder import AzureOpenAIEmbedder
from kyc_pipeline.rules.index import RulesIndexer
from kyc_pipeline.rules.loader import RuleFileError
from kyc_pipeline.rules.pipeline import ingest_rules


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m kyc_pipeline.rules",
        description="Load KYC rules from a JSON file into the Azure AI Search rules index.",
    )
    parser.add_argument("path", type=Path, help="JSON file with a list of rules")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level)
    embedder = AzureOpenAIEmbedder.from_settings(settings.azure_openai)
    indexer = RulesIndexer.from_settings(
        settings.azure_search, settings.azure_openai.embedding_dimensions
    )

    try:
        summary = ingest_rules(args.path, embedder, indexer)
    except RuleFileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"indexed {summary.indexed} rules, removed {len(summary.removed)} old rules")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
