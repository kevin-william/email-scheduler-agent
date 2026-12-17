"""Independent Gmail IMAP/SMTP client."""

from __future__ import annotations

import imaplib
import smtplib
import time
from contextlib import contextmanager
from typing import Iterator

from gmail_client.config import GmailConfig
from gmail_client.exceptions import (
    GmailAuthError,
    GmailFolderError,
    GmailOperationError,
)
from gmail_client.models import EmailMessageData, FolderInfo, SendResult
from gmail_client.parser import (
    build_reply_message,
    parse_imap_list_line,
    parse_raw_email,
    quote_imap_mailbox,
)


class GmailClient:
    """High-level IMAP/SMTP client for reading, replying, managing folders, and moving emails."""

    def __init__(self, config: GmailConfig) -> None:
        self.config = config

    @contextmanager
    def _imap_session(self, mailbox: str | None = None) -> Iterator[imaplib.IMAP4_SSL]:
        self.config.require_credentials()
        try:
            imap = imaplib.IMAP4_SSL(
                self.config.imap_host,
                self.config.imap_port,
                timeout=self.config.timeout_seconds,
            )
            imap.login(self.config.email_address, self.config.app_password)
        except imaplib.IMAP4.error as exc:
            raise GmailAuthError(f"IMAP login failed: {exc}") from exc
        except OSError as exc:
            raise GmailOperationError(f"IMAP connection error: {exc}") from exc

        try:
            if mailbox is not None:
                status, data = imap.select(quote_imap_mailbox(mailbox), readonly=False)
                if status != "OK":
                    raise GmailFolderError(f"Failed to select mailbox '{mailbox}': {data}")
            yield imap
        finally:
            try:
                imap.logout()
            except Exception:
                pass

    def list_folders(self) -> list[FolderInfo]:
        """List all IMAP folders / Gmail labels."""
        with self._imap_session() as imap:
            status, items = imap.list()
            if status != "OK":
                raise GmailFolderError(f"Failed to list IMAP folders: {items}")
            folders: list[FolderInfo] = []
            for item in items or []:
                if not item:
                    continue
                parsed = parse_imap_list_line(item)
                if parsed is not None:
                    folders.append(parsed)
            return folders

    def create_folder(self, folder_name: str) -> FolderInfo:
        """Create a new IMAP folder / Gmail label."""
        clean_name = folder_name.strip()
        if not clean_name:
            raise GmailFolderError("Folder name cannot be empty.")

        with self._imap_session() as imap:
            status, data = imap.create(quote_imap_mailbox(clean_name))
            if status != "OK":
                raise GmailFolderError(f"Failed to create folder '{clean_name}': {data}")
        return FolderInfo(name=clean_name)

    def ensure_folder(self, folder_name: str) -> bool:
        """Create the folder only if it does not already exist. Returns True if created."""
        clean_name = folder_name.strip()
        existing = {folder.name for folder in self.list_folders()}
        if clean_name in existing:
            return False
        self.create_folder(clean_name)
        return True

    def detect_drafts_folder(self) -> str:
        """Find the account's Drafts mailbox using the \\Drafts IMAP flag."""
        for folder in self.list_folders():
            if any(flag.lower() == "\\drafts" for flag in folder.flags):
                return folder.name
        return "[Gmail]/Drafts"

    def fetch_emails(
        self,
        *,
        mailbox: str | None = None,
        criteria: str = "ALL",
        limit: int = 10,
        newest_first: bool = True,
    ) -> list[EmailMessageData]:
        """Fetch emails matching an IMAP search criteria using BODY.PEEK[] (does not mark \\Seen)."""
        target_mailbox = mailbox or self.config.default_mailbox
        with self._imap_session(mailbox=target_mailbox) as imap:
            status, data = imap.uid("SEARCH", None, criteria)
            if status != "OK":
                raise GmailOperationError(f"IMAP UID SEARCH failed ({criteria}): {data}")

            raw_uids = data[0].decode("ascii", errors="ignore").split() if data and data[0] else []
            if not raw_uids:
                return []

            if newest_first:
                selected_uids = list(reversed(raw_uids))[:limit] if limit > 0 else list(reversed(raw_uids))
            else:
                selected_uids = raw_uids[:limit] if limit > 0 else raw_uids

            results: list[EmailMessageData] = []
            for uid in selected_uids:
                msg_data = self._fetch_single_uid(imap, uid=uid, mailbox=target_mailbox)
                if msg_data is not None:
                    results.append(msg_data)
            return results

    def fetch_unread_emails(
        self,
        *,
        mailbox: str | None = None,
        limit: int = 10,
    ) -> list[EmailMessageData]:
        """Convenience wrapper to fetch UNSEEN emails without marking them \\Seen."""
        return self.fetch_emails(mailbox=mailbox, criteria="UNSEEN", limit=limit, newest_first=True)

    def get_email_by_uid(self, uid: str, *, mailbox: str | None = None) -> EmailMessageData | None:
        """Fetch a single email by IMAP UID without marking it \\Seen."""
        target_mailbox = mailbox or self.config.default_mailbox
        with self._imap_session(mailbox=target_mailbox) as imap:
            return self._fetch_single_uid(imap, uid=str(uid), mailbox=target_mailbox)

    def _fetch_single_uid(
        self,
        imap: imaplib.IMAP4_SSL,
        *,
        uid: str,
        mailbox: str,
    ) -> EmailMessageData | None:
        status, fetched = imap.uid("FETCH", str(uid), "(FLAGS BODY.PEEK[])")
        if status != "OK" or not fetched:
            raise GmailOperationError(f"IMAP UID FETCH failed for uid={uid}: {fetched}")

        raw_bytes: bytes | None = None
        is_seen = False
        for item in fetched:
            if isinstance(item, tuple) and len(item) >= 2:
                meta = item[0].decode("ascii", errors="ignore") if isinstance(item[0], bytes) else str(item[0])
                if "\\Seen" in meta:
                    is_seen = True
                if isinstance(item[1], (bytes, bytearray)):
                    raw_bytes = bytes(item[1])
                    break

        if raw_bytes is None:
            return None
        return parse_raw_email(
            raw_bytes,
            uid=str(uid),
            mailbox=mailbox,
            own_email=self.config.email_address,
            is_seen=is_seen,
        )

    def mark_as_seen(self, uid: str, *, mailbox: str | None = None) -> None:
        """Add \\Seen flag to a message UID."""
        self._store_seen_flag(uid, add=True, mailbox=mailbox)

    def mark_as_unseen(self, uid: str, *, mailbox: str | None = None) -> None:
        """Remove \\Seen flag from a message UID."""
        self._store_seen_flag(uid, add=False, mailbox=mailbox)

    def _store_seen_flag(self, uid: str, *, add: bool, mailbox: str | None = None) -> None:
        target_mailbox = mailbox or self.config.default_mailbox
        op = "+FLAGS.SILENT" if add else "-FLAGS.SILENT"
        with self._imap_session(mailbox=target_mailbox) as imap:
            status, data = imap.uid("STORE", str(uid), op, "(\\Seen)")
            if status != "OK":
                raise GmailOperationError(f"Failed to update \\Seen flag for uid={uid}: {data}")

    def move_email(
        self,
        uid: str,
        destination_folder: str,
        *,
        source_mailbox: str | None = None,
        create_destination: bool = False,
    ) -> None:
        """Move an email by UID from source_mailbox to destination_folder."""
        source = source_mailbox or self.config.default_mailbox
        dest = destination_folder.strip()
        if not dest:
            raise GmailFolderError("Destination folder cannot be empty.")

        if create_destination:
            self.ensure_folder(dest)

        quoted_dest = quote_imap_mailbox(dest)
        with self._imap_session(mailbox=source) as imap:
            capabilities = self._get_capabilities(imap)
            if "MOVE" in capabilities:
                status, data = imap.uid("MOVE", str(uid), quoted_dest)
                if status != "OK":
                    raise GmailOperationError(
                        f"IMAP UID MOVE failed for uid={uid} -> '{dest}': {data}"
                    )
                return

            copy_status, copy_data = imap.uid("COPY", str(uid), quoted_dest)
            if copy_status != "OK":
                raise GmailOperationError(
                    f"IMAP UID COPY failed for uid={uid} -> '{dest}': {copy_data}"
                )

            store_status, store_data = imap.uid("STORE", str(uid), "+FLAGS.SILENT", "(\\Deleted)")
            if store_status != "OK":
                raise GmailOperationError(
                    f"IMAP UID STORE \\Deleted failed for uid={uid}: {store_data}"
                )

            if "UIDPLUS" in capabilities:
                exp_status, exp_data = imap.uid("EXPUNGE", str(uid))
            else:
                exp_status, exp_data = imap.expunge()
            if exp_status != "OK":
                raise GmailOperationError(f"IMAP EXPUNGE failed for uid={uid}: {exp_data}")

    @staticmethod
    def _get_capabilities(imap: imaplib.IMAP4_SSL) -> set[str]:
        status, data = imap.capability()
        if status != "OK" or not data:
            return set()
        raw = " ".join(
            chunk.decode("ascii", errors="ignore") if isinstance(chunk, bytes) else str(chunk)
            for chunk in data
            if chunk
        )
        return {token.strip().upper() for token in raw.split() if token.strip()}

    def save_draft_reply(
        self,
        *,
        to_email: str,
        subject: str,
        body_text: str,
        original_message_id: str = "",
        original_references: str = "",
        drafts_folder: str | None = None,
    ) -> SendResult:
        """Save a threaded reply into the Gmail Drafts folder via IMAP APPEND."""
        self.config.require_credentials()
        target_drafts = drafts_folder or self.detect_drafts_folder()
        reply_msg = build_reply_message(
            from_email=self.config.email_address,
            to_email=to_email,
            subject=subject,
            body_text=body_text,
            original_message_id=original_message_id,
            original_references=original_references,
            mark_auto_replied=False,
        )

        with self._imap_session() as imap:
            status, data = imap.append(
                quote_imap_mailbox(target_drafts),
                "\\Draft",
                imaplib.Time2Internaldate(time.time()),
                reply_msg.as_bytes(),
            )
            if status != "OK":
                raise GmailOperationError(
                    f"Failed to append draft to '{target_drafts}': {data}"
                )

        return SendResult(
            mode="draft",
            to_email=to_email,
            subject=str(reply_msg["Subject"]),
            message_id=str(reply_msg["Message-ID"]),
            folder=target_drafts,
        )

    def reply_email(
        self,
        *,
        to_email: str,
        subject: str,
        body_text: str,
        original_message_id: str = "",
        original_references: str = "",
        mark_auto_replied: bool = True,
    ) -> SendResult:
        """Send a threaded reply immediately via SMTP."""
        self.config.require_credentials()
        reply_msg = build_reply_message(
            from_email=self.config.email_address,
            to_email=to_email,
            subject=subject,
            body_text=body_text,
            original_message_id=original_message_id,
            original_references=original_references,
            mark_auto_replied=mark_auto_replied,
        )

        try:
            if self.config.smtp_use_ssl or self.config.smtp_port == 465:
                with smtplib.SMTP_SSL(
                    self.config.smtp_host,
                    self.config.smtp_port,
                    timeout=self.config.timeout_seconds,
                ) as smtp:
                    smtp.login(self.config.email_address, self.config.app_password)
                    smtp.send_message(reply_msg)
            else:
                with smtplib.SMTP(
                    self.config.smtp_host,
                    self.config.smtp_port,
                    timeout=self.config.timeout_seconds,
                ) as smtp:
                    smtp.ehlo()
                    smtp.starttls()
                    smtp.ehlo()
                    smtp.login(self.config.email_address, self.config.app_password)
                    smtp.send_message(reply_msg)
        except smtplib.SMTPAuthenticationError as exc:
            raise GmailAuthError(f"SMTP authentication failed: {exc}") from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise GmailOperationError(f"SMTP send failed: {exc}") from exc

        return SendResult(
            mode="sent",
            to_email=to_email,
            subject=str(reply_msg["Subject"]),
            message_id=str(reply_msg["Message-ID"]),
        )

    def verify_access(self) -> None:
        """Verify credentials and active IMAP + SMTP authentication without side effects."""
        self.config.require_credentials()
        with self._imap_session():
            pass

        try:
            if self.config.smtp_use_ssl or self.config.smtp_port == 465:
                with smtplib.SMTP_SSL(
                    self.config.smtp_host,
                    self.config.smtp_port,
                    timeout=self.config.timeout_seconds,
                ) as smtp:
                    smtp.login(self.config.email_address, self.config.app_password)
            else:
                with smtplib.SMTP(
                    self.config.smtp_host,
                    self.config.smtp_port,
                    timeout=self.config.timeout_seconds,
                ) as smtp:
                    smtp.ehlo()
                    smtp.starttls()
                    smtp.ehlo()
                    smtp.login(self.config.email_address, self.config.app_password)
        except smtplib.SMTPAuthenticationError as exc:
            raise GmailAuthError(f"SMTP authentication failed: {exc}") from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise GmailOperationError(f"SMTP connection failed: {exc}") from exc
