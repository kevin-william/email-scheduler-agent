"""Runtime context shared across LangChain scheduling tools (HTTP API-only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx


@dataclass(slots=True)
class ToolContext:
    """Hidden execution context injected into scheduling tools (never exposed to LLM)."""

    api_client: httpx.Client
    sender_email: str
    sender_name: str = ""
    source_message_id: str = ""
    imap_uid: str = ""
    mailbox_folder: str = "INBOX"
    email_subject: str = ""
    email_body: str = ""
    timezone: str = "America/Sao_Paulo"
    default_duration_minutes: int = 30
    action_mode: Literal["dry_run", "draft", "auto_send"] = "draft"
    raw_llm_trace: str | None = None
    security_incidents: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.sender_email = self.sender_email.strip().lower()
        self.sender_name = self.sender_name.strip()
        ZoneInfo(self.timezone)

    @property
    def dry_run(self) -> bool:
        """Return True when tools must validate without mutating business state via API."""
        return self.action_mode == "dry_run"

    @property
    def tz(self) -> ZoneInfo:
        """Return configured ZoneInfo for local datetime normalization."""
        return ZoneInfo(self.timezone)
