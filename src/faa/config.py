"""Project configuration via pydantic-settings and environment variables.

Values come from (highest priority first): real environment variables, then `.env`
in the repo root, then the defaults below. Keys are never hard-coded.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

# Product scope (docs/DECISIONS.md, ADR-001). Confirmed against competitions.json.
WC2022_COMPETITION_ID = 43
WC2022_SEASON_ID = 106
WC2022_EXPECTED_MATCHES = 64

LLMProvider = Literal["anthropic", "groq", "azure"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Paths ---------------------------------------------------------------
    data_dir: Path = Field(default=REPO_ROOT / "data", alias="FAA_DATA_DIR")

    # --- LLM -----------------------------------------------------------------
    llm_provider: LLMProvider = Field(default="anthropic", alias="FAA_LLM_PROVIDER")
    llm_model: str = Field(default="claude-opus-5-5", alias="FAA_LLM_MODEL")
    llm_eval_model: str = Field(default="claude-sonnet-5-5", alias="FAA_LLM_EVAL_MODEL")

    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    groq_api_key: SecretStr | None = Field(default=None, alias="GROQ_API_KEY")
    azure_openai_api_key: SecretStr | None = Field(default=None, alias="AZURE_OPENAI_API_KEY")
    azure_openai_endpoint: str | None = Field(default=None, alias="AZURE_OPENAI_ENDPOINT")

    # --- Derived paths ---------------------------------------------------------
    @property
    def raw_dir(self) -> Path:
        """Cached StatsBomb JSON."""
        return self.data_dir / "raw"

    @property
    def parquet_dir(self) -> Path:
        return self.data_dir / "parquet"

    @property
    def analyst_db_path(self) -> Path:
        """WC 2022 product database (full schema)."""
        return self.data_dir / "analyst.duckdb"

    @property
    def training_db_path(self) -> Path:
        """Pooled multi-competition shot store for model training."""
        return self.data_dir / "training.duckdb"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
