"""Independent Gmail IMAP/SMTP client library."""

from gmail_client.client import GmailClient
from gmail_client.config import GmailConfig
from gmail_client.exceptions import (
    GmailAuthError,
    GmailClientError,
    GmailFolderError,
    GmailOperationError,
)
from gmail_client.models import EmailMessageData, FolderInfo, SendResult

__all__ = [
    "EmailMessageData",
    "FolderInfo",
    "GmailAuthError",
    "GmailClient",
    "GmailClientError",
    "GmailConfig",
    "GmailFolderError",
    "GmailOperationError",
    "SendResult",
]
