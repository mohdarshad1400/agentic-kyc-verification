from kyc_pipeline.config import Settings


def test_nested_env_vars_are_loaded(monkeypatch):
    monkeypatch.setenv("AZURE_SEARCH__RULES_INDEX_NAME", "kyc-rules-v2")
    settings = Settings(_env_file=None)
    assert settings.azure_search.rules_index_name == "kyc-rules-v2"


def test_secrets_are_masked(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI__API_KEY", "super-secret")
    settings = Settings(_env_file=None)
    assert "super-secret" not in repr(settings)
    assert settings.azure_openai.api_key.get_secret_value() == "super-secret"


def test_defaults_work_without_env():
    settings = Settings(_env_file=None)
    assert settings.environment == "local"
    assert settings.doc_intelligence.model_id == "prebuilt-layout"
