from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables or a .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Support Autopilot"
    environment: str = "development"
    database_url: str = "sqlite:///./support.db"
    log_level: str = "INFO"
    auto_create_schema: bool = True

    # --- Classification provider -------------------------------------------------
    provider: Literal["heuristic", "openai"] = "heuristic"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 20.0
    llm_max_retries: int = 1

    # --- Decision policy ----------------------------------------------------------
    confidence_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    negative_sentiment_threshold: float = Field(default=-0.5, ge=-1.0, le=1.0)
    max_message_chars: int = 4000
    repeat_contact_window_hours: int = 24
    repeat_contact_limit: int = 3

    # --- Access control -----------------------------------------------------------
    admin_api_key: str | None = None
    webhook_secret: str | None = None
    rate_limit_per_minute: int = 120
    max_request_bytes: int = 1_048_576

    # --- Agent inbox UI ------------------------------------------------------------
    session_secret: str | None = None
    session_https_only: bool = False
    session_max_age_seconds: int = 28800
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None
    bootstrap_admin_name: str = "Owner"
    # --- Outbound integrations ----------------------------------------------------
    outbound_webhook_url: str | None = None
    escalation_webhook_url: str | None = None
    outbound_webhook_secret: str | None = None
    notification_timeout_seconds: float = 5.0
    delivery_max_attempts: int = 5
    delivery_poll_seconds: float = 15.0
    delivery_base_backoff_seconds: float = 30.0
    delivery_worker_enabled: bool = True
    delivery_immediate_dispatch: bool = True

    # --- Reply copy ---------------------------------------------------------------
    business_name: str = "Acme Store"
    business_hours: str = "Monday to Friday, 9:00-17:00"
    support_email: str = "support@example.com"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
