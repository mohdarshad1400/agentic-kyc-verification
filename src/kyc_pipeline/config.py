"""Application settings, loaded from environment variables or a .env file.

Settings are grouped per Azure service so each client only receives what it needs.
Secrets use SecretStr so they never show up in logs or reprs.
"""

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AzureOpenAISettings(BaseModel):
    endpoint: str = ""
    api_key: SecretStr = SecretStr("")
    api_version: str = "2024-10-21"
    chat_deployment: str = "gpt-4o"
    embedding_deployment: str = "text-embedding-3-large"
    embedding_dimensions: int = 3072


class AzureSearchSettings(BaseModel):
    endpoint: str = ""
    api_key: SecretStr = SecretStr("")
    # Index of KYC and compliance rules, used by the validation agent
    rules_index_name: str = "kyc-rules"


class DocumentIntelligenceSettings(BaseModel):
    endpoint: str = ""
    api_key: SecretStr = SecretStr("")
    model_id: str = "prebuilt-layout"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_nested_delimiter="__",
        extra="ignore",
    )

    app_name: str = "agentic-kyc"
    environment: Literal["local", "dev", "staging", "prod"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    azure_openai: AzureOpenAISettings = AzureOpenAISettings()
    azure_search: AzureSearchSettings = AzureSearchSettings()
    doc_intelligence: DocumentIntelligenceSettings = DocumentIntelligenceSettings()

    database_url: SecretStr = SecretStr("postgresql://kyc:kyc@localhost:5432/kyc")


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance. Use as a FastAPI dependency."""
    return Settings()
