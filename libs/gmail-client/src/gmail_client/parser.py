"""MIME email parsing, RFC 5322 reply building, and IMAP response helpers."""

from __future__ import annotations

import email
import html
import re
from email.header import decode_header
from email.message import EmailMessage, Message
from email.utils import getaddresses, make_msgid, parsedate_to_datetime
from html.parser import HTMLParser

from gmail_client.models import EmailMessageData, FolderInfo

_LIST_LINE_RE = re.compile(
    r'^\((?P<flags>[^)]*)\)\s+"?(?P<delim>NIL|[^"\s]+)"?\s+(?P<name>.+)$'
)
_NO_REPLY_LOCALPARTS = ("noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon", "postmaster")


class _HTMLTextExtractor(HTMLParser):
    """Minimal stdlib HTML-to-text extractor without external dependencies."""

    def __init__(self) -> None:
        super().__init__()
        self._chunks: list[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._skip = True
        elif tag in {"br", "p", "div", "li", "tr"}:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._chunks.append(data)

    def get_text(self) -> str:
        text = html.unescape("".join(self._chunks))
        lines = [line.strip() for line in text.splitlines()]
        return "\n".join(line for line in lines if line)


def decode_mime_header(value: str | None) -> str:
    """Decode RFC 2047 encoded header values safely."""
    if not value:
        return ""
    decoded_parts: list[str] = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            encoding = charset or "utf-8"
            try:
                decoded_parts.append(chunk.decode(encoding, errors="replace"))
            except LookupError:
                decoded_parts.append(chunk.decode("utf-8", errors="replace"))
        else:
            decoded_parts.append(chunk)
    return "".join(decoded_parts).strip()


def strip_html(raw_html: str) -> str:
    """Convert HTML body to readable plain text."""
    parser = _HTMLTextExtractor()
    parser.feed(raw_html)
    parser.close()
    return parser.get_text()


def extract_body_text(msg: Message) -> str:
    """Extract preferred plain-text body, falling back to stripped HTML."""
    plain_parts: list[str] = []
    html_parts: list[str] = []

    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        content_disposition = str(part.get("Content-Disposition") or "").lower()
        if "attachment" in content_disposition:
            continue
        content_type = part.get_content_type()
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            text = payload.decode(charset, errors="replace")
        except LookupError:
            text = payload.decode("utf-8", errors="replace")

        if content_type == "text/plain":
            plain_parts.append(text.strip())
        elif content_type == "text/html":
            html_parts.append(text)

    if plain_parts:
        return "\n\n".join(p for p in plain_parts if p).strip()
    if html_parts:
        return strip_html("\n\n".join(html_parts)).strip()
    return ""


def detect_automated_email(msg: Message, sender_email: str, own_email: str = "") -> bool:
    """Identify newsletters, bounces, auto-replies, and self-sent messages."""
    auto_submitted = str(msg.get("Auto-Submitted") or "").strip().lower()
    if auto_submitted and auto_submitted != "no":
        return True

    precedence = str(msg.get("Precedence") or "").strip().lower()
    if precedence in {"bulk", "list", "junk", "auto_reply"}:
        return True

    if msg.get("List-Unsubscribe") or msg.get("X-Autoreply") or msg.get("X-Autorespond"):
        return True

    sender_lower = sender_email.lower().strip()
    if own_email and sender_lower == own_email.lower().strip():
        return True

    localpart = sender_lower.split("@", 1)[0]
    return any(token in localpart for token in _NO_REPLY_LOCALPARTS)


def parse_raw_email(
    raw_bytes: bytes,
    *,
    uid: str,
    mailbox: str = "INBOX",
    own_email: str = "",
    is_seen: bool = False,
) -> EmailMessageData:
    """Parse raw RFC 5322 email bytes into EmailMessageData."""
    msg = email.message_from_bytes(raw_bytes)

    from_addrs = getaddresses([decode_mime_header(msg.get("From"))])
    sender_name, sender_email = from_addrs[0] if from_addrs else ("", "")

    to_addrs = getaddresses([decode_mime_header(v) for v in msg.get_all("To", [])])
    to_emails = [addr for _, addr in to_addrs if addr]

    raw_date = msg.get("Date")
    parsed_date = None
    if raw_date:
        try:
            parsed_date = parsedate_to_datetime(raw_date)
        except (TypeError, ValueError):
            parsed_date = None

    message_id = (msg.get("Message-ID") or f"<uid-{uid}@local.invalid>").strip()
    subject = decode_mime_header(msg.get("Subject"))
    in_reply_to = (msg.get("In-Reply-To") or "").strip()
    references = (msg.get("References") or "").strip()

    return EmailMessageData(
        uid=str(uid),
        mailbox=mailbox,
        message_id=message_id,
        sender_name=sender_name,
        sender_email=sender_email,
        to_emails=to_emails,
        subject=subject,
        body_text=extract_body_text(msg),
        date=parsed_date,
        in_reply_to=in_reply_to,
        references=references,
        is_automated=detect_automated_email(msg, sender_email, own_email=own_email),
        is_seen=is_seen,
    )


def build_reply_message(
    *,
    from_email: str,
    to_email: str,
    subject: str,
    body_text: str,
    original_message_id: str = "",
    original_references: str = "",
    mark_auto_replied: bool = False,
) -> EmailMessage:
    """Build an RFC 5322 compliant reply EmailMessage."""
    reply = EmailMessage()
    reply["From"] = from_email
    reply["To"] = to_email
    reply["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    reply["Message-ID"] = make_msgid()

    if original_message_id:
        reply["In-Reply-To"] = original_message_id
        refs = [r for r in original_references.split() if r]
        if original_message_id not in refs:
            refs.append(original_message_id)
        reply["References"] = " ".join(refs)

    if mark_auto_replied:
        reply["Auto-Submitted"] = "auto-replied"

    reply.set_content(body_text)
    return reply


def quote_imap_mailbox(name: str) -> str:
    """Quote an IMAP mailbox name safely when it contains spaces or special chars."""
    stripped = name.strip()
    if stripped.startswith('"') and stripped.endswith('"'):
        return stripped
    escaped = stripped.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def parse_imap_list_line(raw_line: bytes | str) -> FolderInfo | None:
    """Parse one IMAP LIST response line into FolderInfo."""
    text = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, bytes) else raw_line
    match = _LIST_LINE_RE.match(text.strip())
    if not match:
        return None
    flags = [f.strip() for f in match.group("flags").split() if f.strip()]
    delim = match.group("delim")
    if delim == "NIL":
        delim = "/"
    name = match.group("name").strip()
    if name.startswith('"') and name.endswith('"') and len(name) >= 2:
        name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return FolderInfo(name=name, delimiter=delim, flags=flags)
