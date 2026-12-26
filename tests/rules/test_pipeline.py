import json

import pytest

from kyc_pipeline.rules import __main__ as cli
from kyc_pipeline.rules.loader import RuleFileError
from kyc_pipeline.rules.pipeline import ingest_rules
from tests.rules.mocks import MockEmbedder


class RecordingIndexer:
    def __init__(self, fail_upload: bool = False):
        self.steps: list[str] = []
        self.fail_upload = fail_upload
        self.keep_ids: set[str] = set()

    def ensure_index(self):
        self.steps.append("ensure_index")

    def upload(self, rules, vectors):
        self.steps.append("upload")
        if self.fail_upload:
            raise RuntimeError("upload failed")
        return len(rules)

    def remove_stale(self, keep_ids):
        self.steps.append("remove_stale")
        self.keep_ids = keep_ids
        return ["KYC-OLD-001"]


def write_rules(path, count: int = 2):
    rules = [
        {
            "rule_id": f"KYC-ADR-00{i}",
            "title": f"Rule {i} title",
            "text": "Some rule text that is long enough.",
            "applies_to": ["address_proof"],
            "source": "test",
        }
        for i in range(1, count + 1)
    ]
    path.write_text(json.dumps(rules))
    return path


def test_ingest_runs_steps_in_order(tmp_path):
    indexer = RecordingIndexer()
    embedder = MockEmbedder()

    summary = ingest_rules(write_rules(tmp_path / "r.json"), embedder, indexer)

    assert indexer.steps == ["ensure_index", "upload", "remove_stale"]
    assert indexer.keep_ids == {"KYC-ADR-001", "KYC-ADR-002"}
    assert summary.indexed == 2
    assert summary.removed == ["KYC-OLD-001"]
    assert embedder.calls[0][0].startswith("Rule 1 title\n")


def test_broken_file_changes_nothing(tmp_path):
    path = tmp_path / "r.json"
    path.write_text("not json")
    indexer = RecordingIndexer()

    with pytest.raises(RuleFileError):
        ingest_rules(path, MockEmbedder(), indexer)

    assert indexer.steps == []


def test_failed_upload_does_not_remove_old_rules(tmp_path):
    indexer = RecordingIndexer(fail_upload=True)

    with pytest.raises(RuntimeError):
        ingest_rules(write_rules(tmp_path / "r.json"), MockEmbedder(), indexer)

    assert "remove_stale" not in indexer.steps


def test_cli_reports_bad_file(tmp_path, monkeypatch, capsys):
    path = tmp_path / "r.json"
    path.write_text("not json")
    monkeypatch.setattr(cli.AzureOpenAIEmbedder, "from_settings", lambda s: MockEmbedder())
    monkeypatch.setattr(cli.RulesIndexer, "from_settings", lambda s, d: RecordingIndexer())

    assert cli.main([str(path)]) == 1
    assert "cannot read" in capsys.readouterr().err


def test_cli_prints_summary(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.AzureOpenAIEmbedder, "from_settings", lambda s: MockEmbedder())
    monkeypatch.setattr(cli.RulesIndexer, "from_settings", lambda s, d: RecordingIndexer())

    assert cli.main([str(write_rules(tmp_path / "r.json"))]) == 0
    assert "indexed 2 rules, removed 1 old rules" in capsys.readouterr().out
