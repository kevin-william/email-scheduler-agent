"""Runtime context shared across LangChain scheduling tools."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy.orm import Session

from email_monitor.config import Settings
from email_monitor.services.clients import normalize_email


@dataclass(slots=True)
class ToolContext:
    """Hidden execution context injected into scheduling tools (never exposed to LLM)."""

    session: Session
    settings: Settings
    sender_email: str
    sender_name: str = ""
    source_message_id: str = ""
    imap_uid: str = ""
    mailbox_folder: str = "INBOX"
    email_subject: str = ""
    email_body: str = ""
    action_mode: Literal["dry_run", "draft", "auto_send"] = "draft"
    raw_llm_trace: str | None = None
    security_incidents: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.sender_email = normalize_email(self.sender_email)
        self.sender_name = self.sender_name.strip()

    @property
    def dry_run(self) -> bool:
        """Return True when tools must validate without committing business mutations."""
        return self.action_mode == "dry_run"
