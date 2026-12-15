"""Exceptions raised by the gmail-client library."""


class GmailClientError(Exception):
    """Base exception for all Gmail client failures."""


class GmailAuthError(GmailClientError):
    """Raised when IMAP/SMTP authentication fails or credentials are missing."""


class GmailFolderError(GmailClientError):
    """Raised when listing, selecting, or creating an IMAP folder fails."""


class GmailOperationError(GmailClientError):
    """Raised when fetching, sending, drafting, or moving a message fails."""
