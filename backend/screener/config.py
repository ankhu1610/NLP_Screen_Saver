from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore", env_ignore_empty=True)

    runtime_mode: Literal["local", "compose"] = "local"
    data_source: Literal["fixture", "live"] = "fixture"
    local_db: Path = ROOT / "data/local/screener.sqlite3"
    data_snapshot_repo: str | None = None
    data_snapshot_token: SecretStr | None = None
    database_url_app: SecretStr | None = None
    database_url_ro: SecretStr | None = None
    database_url_etl: SecretStr | None = None
    database_url_owner: SecretStr | None = None
    redis_url: SecretStr | None = None
    llm_provider: Literal["openai", "gemini"] = "openai"
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_model_parser: str = "gpt-6.2-sol"
    llm_effort_parser: Literal["low", "medium", "high"] = "low"
    llm_daily_cap_per_user: int = 300
    llm_monthly_budget_usd: float = 20
    llm_input_usd_per_million: float = 2.0
    llm_cached_usd_per_million: float = 0.1
    llm_output_usd_per_million: float = 10.0
    operator_email: str | None = None
    session_secure: bool = False
    demo_access: bool = True
    expose_internal_metrics: bool = True
    smtp_host: str | None = None
    smtp_port: int = 1025
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = False
    mail_from: str = "screener@localhost"
    public_base_url: str = "http://localhost:8080"
    unsubscribe_secret: SecretStr | None = None
    health_timeout_seconds: int = Field(default=2, ge=1, le=10)
    log_level: str = "INFO"

    def llm_api_key(self) -> str | None:
        """Key for the configured parser provider; None means the offline grammar is used."""
        secret = self.gemini_api_key if self.llm_provider == "gemini" else self.openai_api_key
        value = secret.get_secret_value().strip() if secret else ""
        return value or None
