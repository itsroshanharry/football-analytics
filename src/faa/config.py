"""Project configuration via pydantic-settings and environment variables.

Values come from (highest priority first): real environment variables, then `.env`
in the repo root, then the defaults below. Keys are never hard-coded.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

# Product scope (docs/DECISIONS.md, ADR-001). Confirmed against competitions.json.
WC2022_COMPETITION_ID = 43
WC2022_SEASON_ID = 106
WC2022_EXPECTED_MATCHES = 64

EffortSetting = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- Paths ---------------------------------------------------------------
    data_dir: Path = Field(default=REPO_ROOT / "data", alias="FAA_DATA_DIR")
    logs_dir: Path = Field(default=REPO_ROOT / "logs", alias="FAA_LOGS_DIR")

    # --- Ingestion ---------------------------------------------------------------
    open_data_base_url: str = Field(
        default="https://raw.githubusercontent.com/hudl/open-data/master/data",
        alias="FAA_OPEN_DATA_BASE_URL",
    )
    ingest_concurrency: int = Field(default=4, gt=0, alias="FAA_INGEST_CONCURRENCY")
    duckdb_memory_limit: str = Field(default="2GB", alias="FAA_DUCKDB_MEMORY_LIMIT")

    # --- LLM: which model ------------------------------------------------------
    # Spec strings "<provider>:<model id>" (see faa.llm.providers). Switching model or
    # provider is a config change only. Defaults chosen from probes and whole-agent runs:
    # DECISIONS.md ADR-024; fallbacks below (ADR-025).
    llm_model: str = Field(default="prime:openai/gpt-6-luna", alias="FAA_LLM_MODEL")
    # Optional per-role models for the agent (ADR-022); unset = FAA_LLM_MODEL.
    llm_planner_model: str | None = Field(default=None, alias="FAA_LLM_PLANNER_MODEL")
    llm_composer_model: str | None = Field(default=None, alias="FAA_LLM_COMPOSER_MODEL")
    llm_eval_model: str = Field(default="prime:openai/gpt-6-luna", alias="FAA_LLM_EVAL_MODEL")
    # LLM judge for disputed eval misses and optional quality grades (ADR-027).
    llm_judge_model: str = Field(
        default="prime:google/gemini-2.5-flash", alias="FAA_LLM_JUDGE_MODEL"
    )
    # The app falls back along this chain (comma-separated specs) when a provider fails
    # (ADR-025). Probes and evals never fall back: they measure one model.
    llm_fallback_models: str = Field(
        default="prime:openai/gpt-oss-120b,prime:google/gemini-2.5-flash",
        alias="FAA_LLM_FALLBACK_MODELS",
    )

    # --- LLM: generation + cost safety (docs/LLM_PROVIDERS.md) ----------------
    llm_max_tokens: int = Field(default=4096, gt=0, alias="FAA_LLM_MAX_TOKENS")
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0, alias="FAA_LLM_TEMPERATURE")
    llm_effort: EffortSetting | None = Field(default="low", alias="FAA_LLM_EFFORT")
    llm_max_concurrency: int = Field(default=8, gt=0, alias="FAA_LLM_MAX_CONCURRENCY")
    llm_max_retries: int = Field(default=4, ge=0, alias="FAA_LLM_MAX_RETRIES")
    llm_timeout_s: float = Field(default=120.0, gt=0, alias="FAA_LLM_TIMEOUT_S")
    # Hard stop for one run (probe, eval, report batch) based on measured cost.
    llm_run_budget_usd: float = Field(default=0.50, gt=0, alias="FAA_LLM_RUN_BUDGET_USD")

    # --- Public chat: spend and rate limits (faa.api.limits, ADR-032) -----------
    chat_question_usd: float = Field(default=0.05, gt=0, alias="FAA_CHAT_QUESTION_USD")
    chat_visitor_daily_usd: float = Field(default=0.50, gt=0, alias="FAA_CHAT_VISITOR_DAILY_USD")
    chat_visitor_per_hour: int = Field(default=10, gt=0, alias="FAA_CHAT_VISITOR_PER_HOUR")
    chat_site_daily_usd: float = Field(default=2.00, gt=0, alias="FAA_CHAT_SITE_DAILY_USD")
    chat_max_concurrent: int = Field(default=10, gt=0, alias="FAA_CHAT_MAX_CONCURRENT")
    # Header with the visitor's IP, set by a proxy we trust (CF-Connecting-IP behind
    # Cloudflare). Unset: the socket's peer address. Never trust it without the proxy.
    client_ip_header: str | None = Field(default=None, alias="FAA_CLIENT_IP_HEADER")

    # --- LLM: credentials (one per provider; only the ones you use are needed) --
    prime_api_key: SecretStr | None = Field(default=None, alias="PRIME_API_KEY")
    prime_team_id: str | None = Field(default=None, alias="PRIME_TEAM_ID")
    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    openai_api_key: SecretStr | None = Field(default=None, alias="OPENAI_API_KEY")
    groq_api_key: SecretStr | None = Field(default=None, alias="GROQ_API_KEY")
    # Any other OpenAI-compatible server: Azure OpenAI v1, vLLM, LiteLLM, OpenRouter...
    custom_llm_api_key: SecretStr | None = Field(default=None, alias="CUSTOM_LLM_API_KEY")
    custom_llm_base_url: str | None = Field(default=None, alias="CUSTOM_LLM_BASE_URL")

    @field_validator("llm_effort", mode="before")
    @classmethod
    def _blank_effort_is_none(cls, v: object) -> object:
        """`FAA_LLM_EFFORT=` or `none` means: do not send an effort/reasoning setting."""
        if isinstance(v, str) and v.strip().lower() in {"", "none"}:
            return None
        return v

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
