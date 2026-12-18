"""Application configuration loaded from .env and environment variables."""

from __future__ import annotations

from datetime import time
from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER_API_KEYS = {
    "changeme",
    "your-api-key",
    "sua-chave",
    "opencode-api-key",
    "sk-placeholder",
    "google-api-key",
    "your-google-api-key",
    "sua-chave-google",
}
_GOOGLE_COMPAT_SUFFIXES = ("/v1beta/openai", "/v1/openai", "/v1beta")


def normalize_google_base_url(value: object) -> str:
    """Strip whitespace, trailing slashes, and OpenAI-compat suffixes from Google base URL."""
    if value is None:
        return ""
    clean = str(value).strip().rstrip("/")
    lowered = clean.lower()
    for suffix in _GOOGLE_COMPAT_SUFFIXES:
        if lowered.endswith(suffix):
            clean = clean[: -len(suffix)].rstrip("/")
            break
    return clean
_PLACEHOLDER_GMAIL_ADDRESSES = {
    "seu.email@gmail.com",
    "your.email@gmail.com",
    "seu_email@gmail.com",
}
_PLACEHOLDER_GMAIL_PASSWORDS = {
    "xxxx-xxxx-xxxx-xxxx",
    "your-app-password",
    "changeme",
    "sua-senha-de-app",
}


class Settings(BaseSettings):
    """Runtime settings for the appointments API and future email monitor."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gmail IMAP/SMTP
    gmail_address: str = ""
    gmail_app_password: SecretStr = Field(default=SecretStr(""))
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_use_ssl: bool = False
    imap_mailbox: str = "INBOX"
    action_mode: Literal["draft", "auto_send"] = "draft"
    mark_as_seen: bool = False
    max_emails_per_poll: int = Field(default=10, ge=1, le=100)
    poll_interval_seconds: int = Field(default=30, ge=1, le=3600)

    # PostgreSQL
    database_url: str = (
        "postgresql+psycopg://scheduler:scheduler_dev_pass@127.0.0.1:5432/email_monitor"
    )

    # Clinic / scheduling rules
    clinic_name: str = "Consultorio Exemplo"
    timezone: str = "America/Sao_Paulo"
    business_hours_start: str = "09:00"
    business_hours_end: str = "18:00"
    appointment_duration_minutes: int = Field(default=30, ge=10, le=240)
    work_days: str = "0,1,2,3,4"

    # API server & client
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_base_url: str = "http://127.0.0.1:8000"
    api_timeout_seconds: float = Field(default=15.0, ge=1.0)

    # LLM provider selection & Google GenAI (native)
    llm_provider: Literal["google", "openai_compat"] = "google"
    google_api_key: SecretStr = Field(default=SecretStr(""))
    google_base_url: str = "https://generativelanguage.googleapis.com"
    google_models_url: str = ""
    google_model: str = "gemini-2.5-flash"

    # LLM (OpenAI-compatible / OpenCode Go)
    opencode_api_key: SecretStr = Field(default=SecretStr(""))
    opencode_base_url: str = "https://opencode.ai/inference/go/openai/v1"
    opencode_models_url: str = "https://opencode.ai/inference/go/v1/models"
    opencode_model: str = "glm-5.3"
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    llm_timeout_seconds: float = Field(default=60.0, ge=5.0)
    llm_max_iterations: int = Field(default=8, ge=2, le=20)

    @field_validator("google_base_url", mode="before")
    @classmethod
    def _normalize_google_base_url(cls, value: object) -> str:
        return normalize_google_base_url(value)

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        ZoneInfo(value)
        return value

    @field_validator("business_hours_start", "business_hours_end")
    @classmethod
    def _validate_hhmm(cls, value: str) -> str:
        time.fromisoformat(value)
        return value

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def start_time(self) -> time:
        return time.fromisoformat(self.business_hours_start)

    @property
    def end_time(self) -> time:
        return time.fromisoformat(self.business_hours_end)

    @property
    def work_day_numbers(self) -> set[int]:
        return {int(p.strip()) for p in self.work_days.split(",") if p.strip()}

    @property
    def resolved_google_models_url(self) -> str:
        """Return explicit GOOGLE_MODELS_URL or derive /v1beta/models from normalized base URL."""
        explicit = self.google_models_url.strip()
        if explicit:
            return explicit
        base = self.google_base_url.strip().rstrip("/")
        return f"{base}/v1beta/models" if base else ""

    @property
    def active_llm_api_key(self) -> str:
        """Return the raw API key string for the currently selected LLM provider."""
        if self.llm_provider == "google":
            return self.google_api_key.get_secret_value()
        return self.opencode_api_key.get_secret_value()

    def validate_llm_credentials(self) -> None:
        """Raise ValueError if active LLM provider credentials, model, or URLs are invalid."""
        if self.llm_provider == "google":
            api_key = self.google_api_key.get_secret_value().strip()
            if not api_key or api_key.lower() in _PLACEHOLDER_API_KEYS:
                raise ValueError(
                    "GOOGLE_API_KEY must be configured with a real key in .env or environment."
                )
            if not self.google_base_url.strip():
                raise ValueError("GOOGLE_BASE_URL must not be empty.")
            if not self.resolved_google_models_url.strip():
                raise ValueError("GOOGLE_MODELS_URL or GOOGLE_BASE_URL must be configured.")
            if not self.google_model.strip():
                raise ValueError("GOOGLE_MODEL must not be empty.")
            return

        if self.llm_provider == "openai_compat":
            api_key = self.opencode_api_key.get_secret_value().strip()
            if not api_key or api_key.lower() in _PLACEHOLDER_API_KEYS:
                raise ValueError(
                    "OPENCODE_API_KEY must be configured with a real key in .env or environment."
                )
            if not self.opencode_base_url.strip():
                raise ValueError("OPENCODE_BASE_URL must not be empty.")
            if not self.opencode_models_url.strip():
                raise ValueError("OPENCODE_MODELS_URL must not be empty.")
            if not self.opencode_model.strip():
                raise ValueError("OPENCODE_MODEL must not be empty.")
            return

        raise ValueError(f"Unsupported LLM_PROVIDER: {self.llm_provider!r}")

    def validate_gmail_credentials(self) -> None:
        """Raise ValueError if Gmail address or App Password are missing or placeholders."""
        email = self.gmail_address.strip()
        password = self.gmail_app_password.get_secret_value().strip()
        if not email or email.lower() in _PLACEHOLDER_GMAIL_ADDRESSES or "@" not in email:
            raise ValueError(
                "GMAIL_ADDRESS must be configured with a real Gmail account in .env or environment."
            )
        if not password or password.lower() in _PLACEHOLDER_GMAIL_PASSWORDS:
            raise ValueError(
                "GMAIL_APP_PASSWORD must be configured with a real Google App Password in .env or environment."
            )

    def validate_runtime_credentials(self) -> None:
        """Validate all required credentials and target URLs before starting monitor execution."""
        if not self.database_url.strip():
            raise ValueError("DATABASE_URL must not be empty.")
        if not self.api_base_url.strip():
            raise ValueError("API_BASE_URL must not be empty.")
        self.validate_llm_credentials()
        self.validate_gmail_credentials()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
