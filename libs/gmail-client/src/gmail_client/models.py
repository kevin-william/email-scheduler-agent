"""Pydantic data models for emails, folders, and send/move outcomes."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class EmailMessageData(BaseModel):
    """Normalized representation of an email fetched via IMAP."""

    uid: str
    mailbox: str = "INBOX"
    message_id: str
    sender_name: str = ""
    sender_email: str
    to_emails: list[str] = Field(default_factory=list)
    subject: str = ""
    body_text: str = ""
    date: datetime | None = None
    in_reply_to: str = ""
    references: str = ""
    is_automated: bool = False
    is_seen: bool = False


class FolderInfo(BaseModel):
    """IMAP folder / Gmail label metadata."""

    name: str
    delimiter: str = "/"
    flags: list[str] = Field(default_factory=list)


class SendResult(BaseModel):
    """Result of sending a reply or saving a draft."""

    mode: Literal["sent", "draft"]
    to_email: str
    subject: str
    message_id: str = ""
    folder: str = ""
