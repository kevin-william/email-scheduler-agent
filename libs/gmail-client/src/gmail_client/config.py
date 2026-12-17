"""Configuration model for gmail-client."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from gmail_client.exceptions import GmailAuthError


_PLACEHOLDER_EMAILS = {
    "seu.email@gmail.com",
    "your.email@gmail.com",
    "seu_email@gmail.com",
}
_PLACEHOLDER_PASSWORDS = {
    "xxxx-xxxx-xxxx-xxxx",
    "your-app-password",
    "changeme",
    "sua-senha-de-app",
}


class GmailConfig(BaseModel):
    """Connection settings for Gmail IMAP and SMTP."""

    email_address: str = ""
    app_password: str = ""
    imap_host: str = "imap.gmail.com"
    imap_port: int = Field(default=993, ge=1, le=65535)
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_use_ssl: bool = False
    default_mailbox: str = "INBOX"
    timeout_seconds: int = Field(default=30, ge=5)

    @classmethod
    def from_env(cls, env_file: str | Path | None = None) -> GmailConfig:
        """Load configuration from environment variables and optional .env file."""
        if env_file is not None:
            load_dotenv(dotenv_path=env_file, override=False)
        else:
            load_dotenv(override=False)

        smtp_use_ssl_raw = os.getenv("SMTP_USE_SSL", "false").strip().lower()
        return cls(
            email_address=os.getenv("GMAIL_ADDRESS", "").strip(),
            app_password=os.getenv("GMAIL_APP_PASSWORD", "").strip(),
            imap_host=os.getenv("IMAP_HOST", "imap.gmail.com").strip(),
            imap_port=int(os.getenv("IMAP_PORT", "993")),
            smtp_host=os.getenv("SMTP_HOST", "smtp.gmail.com").strip(),
            smtp_port=int(os.getenv("SMTP_PORT", "587")),
            smtp_use_ssl=smtp_use_ssl_raw in {"1", "true", "yes", "on"},
            default_mailbox=os.getenv("IMAP_MAILBOX", "INBOX").strip() or "INBOX",
            timeout_seconds=int(os.getenv("GMAIL_TIMEOUT_SECONDS", "30")),
        )

    def require_credentials(self) -> None:
        """Validate that email_address and app_password are real, non-placeholder values."""
        email = self.email_address.strip()
        password = self.app_password.strip()
        if not email or not password:
            raise GmailAuthError(
                "GMAIL_ADDRESS and GMAIL_APP_PASSWORD must be provided."
            )
        if email.lower() in _PLACEHOLDER_EMAILS or "@" not in email:
            raise GmailAuthError(
                "GMAIL_ADDRESS must be configured with a real Gmail account (placeholder or invalid address detected)."
            )
        if password.lower() in _PLACEHOLDER_PASSWORDS:
            raise GmailAuthError(
                "GMAIL_APP_PASSWORD must be configured with a real Google App Password (placeholder detected)."
            )
