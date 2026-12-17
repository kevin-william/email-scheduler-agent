"""Unit tests for the independent gmail-client library."""

from __future__ import annotations

from email.message import EmailMessage
from unittest.mock import MagicMock, patch

import pytest

from gmail_client import (
    GmailAuthError,
    GmailClient,
    GmailConfig,
    GmailFolderError,
)
from gmail_client.parser import (
    build_reply_message,
    parse_imap_list_line,
    parse_raw_email,
    quote_imap_mailbox,
)


def _sample_raw_email(
    *,
    from_header: str = "Maria Silva <maria@example.com>",
    subject: str = "Agendamento de consulta",
    body: str = "Gostaria de marcar uma consulta na terca as 14h.",
    message_id: str = "<msg-001@example.com>",
    auto_submitted: str | None = None,
) -> bytes:
    msg = EmailMessage()
    msg["From"] = from_header
    msg["To"] = "clinica@gmail.com"
    msg["Subject"] = subject
    msg["Message-ID"] = message_id
    if auto_submitted:
        msg["Auto-Submitted"] = auto_submitted
    msg.set_content(body)
    return msg.as_bytes()


def test_parse_raw_email_and_automated_detection() -> None:
    raw = _sample_raw_email()
    parsed = parse_raw_email(raw, uid="42", mailbox="INBOX", own_email="clinica@gmail.com")
    assert parsed.uid == "42"
    assert parsed.sender_name == "Maria Silva"
    assert parsed.sender_email == "maria@example.com"
    assert parsed.subject == "Agendamento de consulta"
    assert "terca as 14h" in parsed.body_text
    assert parsed.is_automated is False

    auto_raw = _sample_raw_email(auto_submitted="auto-replied")
    auto_parsed = parse_raw_email(auto_raw, uid="43", own_email="clinica@gmail.com")
    assert auto_parsed.is_automated is True


def test_build_reply_message_threading() -> None:
    reply = build_reply_message(
        from_email="clinica@gmail.com",
        to_email="maria@example.com",
        subject="Consulta",
        body_text="Confirmado para terca as 14h.",
        original_message_id="<msg-001@example.com>",
        original_references="<msg-000@example.com>",
        mark_auto_replied=True,
    )
    assert reply["Subject"] == "Re: Consulta"
    assert reply["In-Reply-To"] == "<msg-001@example.com>"
    assert reply["References"] == "<msg-000@example.com> <msg-001@example.com>"
    assert reply["Auto-Submitted"] == "auto-replied"


def test_parse_imap_list_line_and_quoting() -> None:
    folder = parse_imap_list_line(b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Rascunhos"')
    assert folder is not None
    assert folder.name == "[Gmail]/Rascunhos"
    assert "\\Drafts" in folder.flags
    assert quote_imap_mailbox("Consultas/Processados") == '"Consultas/Processados"'


def test_missing_or_placeholder_credentials_raises_auth_error() -> None:
    client = GmailClient(GmailConfig(email_address="", app_password=""))
    with pytest.raises(GmailAuthError):
        client.list_folders()

    placeholder_client = GmailClient(
        GmailConfig(
            email_address="seu.email@gmail.com",
            app_password="xxxx-xxxx-xxxx-xxxx",
        )
    )
    with pytest.raises(GmailAuthError):
        placeholder_client.verify_access()


def test_verify_access_checks_imap_and_smtp_authentication() -> None:
    mock_imap = MagicMock()
    mock_imap.login.return_value = ("OK", [b"Logged in"])
    mock_smtp = MagicMock()
    mock_smtp.__enter__.return_value = mock_smtp

    client = GmailClient(GmailConfig(email_address="clinica@gmail.com", app_password="real-app-pw"))
    with (
        patch("gmail_client.client.imaplib.IMAP4_SSL", return_value=mock_imap),
        patch("gmail_client.client.smtplib.SMTP", return_value=mock_smtp),
    ):
        client.verify_access()

    mock_imap.login.assert_called_once_with("clinica@gmail.com", "real-app-pw")
    mock_smtp.starttls.assert_called_once()
    mock_smtp.login.assert_called_once_with("clinica@gmail.com", "real-app-pw")


def test_list_create_ensure_folders_and_fetch() -> None:
    raw_mail = _sample_raw_email()
    mock_imap = MagicMock()
    mock_imap.login.return_value = ("OK", [b"Logged in"])
    mock_imap.select.return_value = ("OK", [b"1"])
    mock_imap.list.return_value = (
        "OK",
        [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Rascunhos"',
        ],
    )
    mock_imap.create.return_value = ("OK", [b"Created"])
    mock_imap.uid.side_effect = [
        ("OK", [b"101"]),
        ("OK", [(b"101 (FLAGS () BODY[] {123}", raw_mail), b")"]),
    ]

    client = GmailClient(GmailConfig(email_address="clinica@gmail.com", app_password="secret"))
    with patch("gmail_client.client.imaplib.IMAP4_SSL", return_value=mock_imap):
        assert client.detect_drafts_folder() == "[Gmail]/Rascunhos"
        assert client.ensure_folder("INBOX") is False
        assert client.ensure_folder("Consultas/Processados") is True
        mock_imap.create.assert_called_once_with('"Consultas/Processados"')

        unread = client.fetch_unread_emails(limit=5)
        assert len(unread) == 1
        assert unread[0].uid == "101"
        assert unread[0].sender_email == "maria@example.com"


def test_move_email_uses_uid_move_or_copy_fallback() -> None:
    mock_imap = MagicMock()
    mock_imap.login.return_value = ("OK", [b"Logged in"])
    mock_imap.select.return_value = ("OK", [b"1"])
    mock_imap.capability.return_value = ("OK", [b"IMAP4rev1 MOVE UIDPLUS"])
    mock_imap.uid.return_value = ("OK", [b"Moved"])

    client = GmailClient(GmailConfig(email_address="clinica@gmail.com", app_password="secret"))
    with patch("gmail_client.client.imaplib.IMAP4_SSL", return_value=mock_imap):
        client.move_email("101", "Consultas/Processados")
        mock_imap.uid.assert_called_with("MOVE", "101", '"Consultas/Processados"')

    # Fallback when MOVE is absent
    mock_imap_fallback = MagicMock()
    mock_imap_fallback.login.return_value = ("OK", [b"Logged in"])
    mock_imap_fallback.select.return_value = ("OK", [b"1"])
    mock_imap_fallback.capability.return_value = ("OK", [b"IMAP4rev1 UIDPLUS"])
    mock_imap_fallback.uid.return_value = ("OK", [b"OK"])

    with patch("gmail_client.client.imaplib.IMAP4_SSL", return_value=mock_imap_fallback):
        client.move_email("101", "Consultas/Processados")
        calls = [call.args for call in mock_imap_fallback.uid.call_args_list]
        assert ("COPY", "101", '"Consultas/Processados"') in calls
        assert ("STORE", "101", "+FLAGS.SILENT", "(\\Deleted)") in calls
        assert ("EXPUNGE", "101") in calls


def test_save_draft_and_reply_smtp() -> None:
    mock_imap = MagicMock()
    mock_imap.login.return_value = ("OK", [b"Logged in"])
    mock_imap.list.return_value = (
        "OK",
        [b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"'],
    )
    mock_imap.append.return_value = ("OK", [b"Appended"])

    client = GmailClient(GmailConfig(email_address="clinica@gmail.com", app_password="secret"))
    with patch("gmail_client.client.imaplib.IMAP4_SSL", return_value=mock_imap):
        draft_res = client.save_draft_reply(
            to_email="maria@example.com",
            subject="Consulta",
            body_text="Rascunho teste",
            original_message_id="<msg-001@example.com>",
        )
        assert draft_res.mode == "draft"
        assert draft_res.folder == "[Gmail]/Drafts"
        mock_imap.append.assert_called_once()

    mock_smtp = MagicMock()
    mock_smtp.__enter__.return_value = mock_smtp
    with patch("gmail_client.client.smtplib.SMTP", return_value=mock_smtp):
        send_res = client.reply_email(
            to_email="maria@example.com",
            subject="Consulta",
            body_text="Confirmado",
            original_message_id="<msg-001@example.com>",
        )
        assert send_res.mode == "sent"
        assert send_res.subject == "Re: Consulta"
        mock_smtp.starttls.assert_called_once()
        mock_smtp.send_message.assert_called_once()


def test_create_folder_empty_raises() -> None:
    client = GmailClient(GmailConfig(email_address="a@b.com", app_password="pw"))
    with pytest.raises(GmailFolderError):
        client.create_folder("   ")
