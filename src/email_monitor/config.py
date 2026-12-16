"""Application configuration loaded from .env and environment variables."""

from __future__ import annotations

from datetime import time
from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the appointments API and future email monitor."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gmail IMAP/SMTP
    gmail_address: str = ""
    gmail_app_password: str = ""
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_use_ssl: bool = False
    imap_mailbox: str = "INBOX"
    action_mode: Literal["dry_run", "draft", "auto_send"] = "draft"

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
