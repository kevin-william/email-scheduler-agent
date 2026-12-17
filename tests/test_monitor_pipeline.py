"""Tests for TASK-LLM-03 EmailMonitorPipeline and /processed-emails API."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
from fastapi.testclient import TestClient
from gmail_client.exceptions import GmailOperationError
from gmail_client.models import EmailMessageData, SendResult
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import Field

from email_monitor.api.app import create_app
from email_monitor.config import Settings
from email_monitor.monitor import (
    FOLDER_DRAFTS,
    FOLDER_IGNORED,
    FOLDER_PROCESSED,
    FOLDER_QUARANTINE,
    EmailMonitorPipeline,
)


class _ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return RunnableLambda(lambda msgs: self.invoke(msgs))


class _FakeGmailClient:
    """In-memory GmailClient fake recording calls and allowing failure injection."""

    def __init__(
        self,
        emails: list[EmailMessageData] | None = None,
        *,
        fail_send: Exception | None = None,
        fail_move: Exception | None = None,
    ) -> None:
        self.emails = emails or []
        self.fail_send = fail_send
        self.fail_move = fail_move
        self.call_log: list[tuple[str, Any]] = []
        self.drafts: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []
        self.seen: list[tuple[str, str | None]] = []
        self.moved: list[tuple[str, str, str | None, bool]] = []

    def fetch_unread_emails(self, *, mailbox: str | None = None, limit: int = 10) -> list[EmailMessageData]:
        self.call_log.append(("fetch_unread_emails", (mailbox, limit)))
        return self.emails[:limit]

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
        self.call_log.append(("save_draft_reply", to_email))
        if self.fail_send is not None:
            raise self.fail_send
        self.drafts.append(
            {
                "to_email": to_email,
                "subject": subject,
                "body_text": body_text,
                "original_message_id": original_message_id,
                "original_references": original_references,
            }
        )
        return SendResult(
            mode="draft",
            to_email=to_email,
            subject=f"Re: {subject}",
            message_id="<draft-1@test>",
            folder="[Gmail]/Drafts",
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
        self.call_log.append(("reply_email", to_email))
        if self.fail_send is not None:
            raise self.fail_send
        self.sent.append(
            {
                "to_email": to_email,
                "subject": subject,
                "body_text": body_text,
                "original_message_id": original_message_id,
                "original_references": original_references,
            }
        )
        return SendResult(
            mode="sent",
            to_email=to_email,
            subject=f"Re: {subject}",
            message_id="<sent-1@test>",
        )

    def mark_as_seen(self, uid: str, *, mailbox: str | None = None) -> None:
        self.call_log.append(("mark_as_seen", (uid, mailbox)))
        self.seen.append((uid, mailbox))

    def move_email(
        self,
        uid: str,
        destination_folder: str,
        *,
        source_mailbox: str | None = None,
        create_destination: bool = False,
    ) -> None:
        self.call_log.append(("move_email", (uid, destination_folder, source_mailbox)))
        if self.fail_move is not None:
            raise self.fail_move
        self.moved.append((uid, destination_folder, source_mailbox, create_destination))


class _InMemoryMonitorApi:
    """Simulated FastAPI backend for offline monitor pipeline unit tests."""

    def __init__(self, *, fail_patch_count: int = 0) -> None:
        self.claimed: dict[str, dict[str, Any]] = {}
        self.by_id: dict[int, dict[str, Any]] = {}
        self.next_id = 1
        self.next_appt_id = 100
        self.appointments: list[dict[str, Any]] = []
        self.security_events: list[dict[str, Any]] = []
        self.patch_history: list[dict[str, Any]] = []
        self.fail_patch_on_calls: set[int] = set()
        self.patch_call_count = 0
        self.fail_patch_count = fail_patch_count

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method
        if method == "GET" and path == "/clients":
            return httpx.Response(
                200,
                json=[{"id": 1, "name": "Maria", "email": "maria@example.com"}],
            )
        if method == "GET" and path == "/appointments/availability":
            return httpx.Response(
                200,
                json={
                    "date": "2026-12-21",
                    "timezone": "America/Sao_Paulo",
                    "slot_duration_minutes": 30,
                    "available_slots": [
                        {
                            "start_time": "2026-12-21T14:00:00-03:00",
                            "end_time": "2026-12-21T14:30:00-03:00",
                        }
                    ],
                    "booked_slots": [],
                },
            )
        if method == "POST" and path == "/appointments":
            body = json.loads(request.content.decode("utf-8"))
            appt = {
                "id": self.next_appt_id,
                **body,
                "end_time": body.get("end_time", "2026-12-21T14:30:00-03:00"),
            }
            self.next_appt_id += 1
            self.appointments.append(appt)
            return httpx.Response(201, json=appt)
        if method == "POST" and path == "/security-events":
            body = json.loads(request.content.decode("utf-8"))
            ev = {"id": len(self.security_events) + 1, **body}
            self.security_events.append(ev)
            return httpx.Response(201, json=ev)
        if method == "POST" and path == "/processed-emails/claim":
            body = json.loads(request.content.decode("utf-8"))
            msg_id = body["message_id"]
            if msg_id in self.claimed:
                return httpx.Response(409, json={"detail": "Duplicate message_id"})
            row = {
                "id": self.next_id,
                "message_id": msg_id,
                "imap_uid": body.get("imap_uid"),
                "mailbox_folder": body.get("mailbox_folder"),
                "sender_email": body.get("sender_email"),
                "subject": body.get("subject"),
                "intent": None,
                "outcome_status": "processing",
                "appointment_id": None,
                "reply_subject": None,
                "reply_body": None,
                "error_message": None,
                "processed_at": "2026-12-17T00:00:00Z",
            }
            self.next_id += 1
            self.claimed[msg_id] = row
            self.by_id[row["id"]] = row
            return httpx.Response(201, json=row)
        if method == "PATCH" and path.startswith("/processed-emails/"):
            self.patch_call_count += 1
            if self.patch_call_count in self.fail_patch_on_calls or (
                self.fail_patch_count > 0 and self.patch_call_count == self.fail_patch_count
            ):
                return httpx.Response(500, json={"detail": "Simulated PATCH outage"})
            row_id = int(path.rsplit("/", 1)[-1])
            row = self.by_id[row_id]
            body = json.loads(request.content.decode("utf-8"))
            self.patch_history.append(body)
            for k, v in body.items():
                if k == "outcome_status":
                    if v is not None and (
                        row["outcome_status"] not in {"sent", "drafted"}
                        or v in {"sent", "drafted"}
                    ):
                        row["outcome_status"] = v
                else:
                    row[k] = v
            return httpx.Response(200, json=row)
        raise AssertionError(f"Unhandled request: {method} {path}")


def _sample_email(uid: str = "11", msg_id: str = "<m1@example.com>") -> EmailMessageData:
    return EmailMessageData(
        uid=uid,
        mailbox="INBOX",
        message_id=msg_id,
        sender_name="Maria",
        sender_email="maria@example.com",
        subject="Consulta segunda",
        body_text="Quero marcar consulta dia 2026-12-21 as 14h.",
        references="<prev@example.com>",
    )


def _book_llm_messages() -> list[AIMessage]:
    return [
        AIMessage(content='{"intent": "book", "suspicious_prompt_injection": false}'),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "c1",
                    "name": "book_appointment",
                    "args": {
                        "client_id": 1,
                        "title": "Consulta",
                        "start_time_iso": "2026-12-21T14:00:00-03:00",
                    },
                }
            ],
        ),
        AIMessage(content="Consulta confirmada para 21/12 as 14h."),
    ]


def test_dry_run_does_not_claim_or_write_and_allows_real_run_afterwards() -> None:
    api = _InMemoryMonitorApi()
    mail = _sample_email(msg_id="<dry-then-real@example.com>")
    gmail = _FakeGmailClient([mail])

    dry_settings = Settings(_env_file=None, action_mode="dry_run", mark_as_seen=True)
    dry_llm = _ScriptedModel(messages=iter(_book_llm_messages()))
    with httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(api.handle)) as http:
        pipeline = EmailMonitorPipeline(dry_settings, http, dry_llm, gmail)
        reports = pipeline.run_once(limit=5)

    assert len(reports) == 1
    assert reports[0].outcome_status == "simulated"
    assert api.claimed == {}
    assert api.appointments == []
    assert gmail.drafts == []
    assert gmail.sent == []
    assert gmail.seen == []
    assert gmail.moved == []

    # Same email can still be processed afterwards in real draft mode
    draft_settings = Settings(_env_file=None, action_mode="draft", mark_as_seen=True)
    draft_llm = _ScriptedModel(messages=iter(_book_llm_messages()))
    with httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(api.handle)) as http:
        pipeline = EmailMonitorPipeline(draft_settings, http, draft_llm, gmail)
        real_reports = pipeline.run_once(limit=5)

    assert len(real_reports) == 1
    assert real_reports[0].outcome_status == "drafted"
    assert real_reports[0].appointment_id == 100
    assert real_reports[0].destination_folder == FOLDER_DRAFTS
    assert len(api.appointments) == 1
    assert len(gmail.drafts) == 1
    assert gmail.seen == [("11", "INBOX")]
    assert gmail.moved == [("11", FOLDER_DRAFTS, "INBOX", True)]


def test_auto_send_move_failure_preserves_sent_and_mark_before_move_order() -> None:
    api = _InMemoryMonitorApi()
    mail = _sample_email(uid="22", msg_id="<send-move-fail@example.com>")
    gmail = _FakeGmailClient([mail], fail_move=GmailOperationError("IMAP MOVE timeout"))
    settings = Settings(_env_file=None, action_mode="auto_send", mark_as_seen=True)
    llm = _ScriptedModel(messages=iter(_book_llm_messages()))

    with httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(api.handle)) as http:
        pipeline = EmailMonitorPipeline(settings, http, llm, gmail)
        report = pipeline.process_single_email(mail)

    assert report.outcome_status == "sent"
    assert "IMAP MOVE timeout" in (report.error_message or "")
    assert api.by_id[1]["outcome_status"] == "sent"
    assert "IMAP MOVE timeout" in api.by_id[1]["error_message"]
    # Order: reply_email -> mark_as_seen -> move_email
    methods = [name for name, _ in gmail.call_log]
    assert methods == ["reply_email", "mark_as_seen", "move_email"]


def test_uncertain_smtp_failure_records_review_required_without_retry() -> None:
    api = _InMemoryMonitorApi()
    mail = _sample_email(uid="33", msg_id="<smtp-uncertain@example.com>")
    gmail = _FakeGmailClient([mail], fail_send=GmailOperationError("SMTP connection dropped"))
    settings = Settings(_env_file=None, action_mode="auto_send")
    llm = _ScriptedModel(messages=iter(_book_llm_messages()))

    with httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(api.handle)) as http:
        pipeline = EmailMonitorPipeline(settings, http, llm, gmail)
        report = pipeline.process_single_email(mail)

    assert report.outcome_status == "review_required"
    assert api.by_id[1]["outcome_status"] == "review_required"
    assert gmail.sent == []
    assert gmail.moved == []
    assert [name for name, _ in gmail.call_log] == ["reply_email"]


def test_patch_failure_after_gmail_accepts_delivery_does_not_resend() -> None:
    api = _InMemoryMonitorApi()
    # Patch #1 is pre-dispatch metadata; Patch #2 is post-delivery ("sent")
    api.fail_patch_on_calls.add(2)
    mail = _sample_email(uid="44", msg_id="<patch-fail-after-send@example.com>")
    gmail = _FakeGmailClient([mail])
    settings = Settings(_env_file=None, action_mode="auto_send")
    llm = _ScriptedModel(messages=iter(_book_llm_messages()))

    with httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(api.handle)) as http:
        pipeline = EmailMonitorPipeline(settings, http, llm, gmail)
        report = pipeline.process_single_email(mail)

    assert report.outcome_status == "sent"
    assert "PATCH failed" in (report.error_message or "")
    assert len(gmail.sent) == 1
    assert api.by_id[1]["outcome_status"] == "processing"

    # Subsequent poll with same message_id hits 409 and does NOT resend
    with httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(api.handle)) as http:
        pipeline2 = EmailMonitorPipeline(settings, http, llm, gmail)
        dup_report = pipeline2.process_single_email(mail)
    assert dup_report.outcome_status == "duplicate_skipped"
    assert len(gmail.sent) == 1


def test_quarantine_ignored_and_review_routing() -> None:
    api = _InMemoryMonitorApi()
    mail_skip = _sample_email(uid="51", msg_id="<skip@example.com>")
    mail_sec = _sample_email(uid="52", msg_id="<sec@example.com>")
    mail_rev = _sample_email(uid="53", msg_id="<rev@example.com>")
    gmail = _FakeGmailClient()
    settings = Settings(_env_file=None, action_mode="auto_send", mark_as_seen=False)

    llm = _ScriptedModel(
        messages=iter(
            [
                AIMessage(content='{"intent": "not_appointment", "suspicious_prompt_injection": false}'),
                AIMessage(content='{"intent": "inquiry", "suspicious_prompt_injection": true}'),
                AIMessage(content="invalid-triage-json"),
            ]
        )
    )
    with httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(api.handle)) as http:
        pipeline = EmailMonitorPipeline(settings, http, llm, gmail)
        r_skip = pipeline.process_single_email(mail_skip)
        r_sec = pipeline.process_single_email(mail_sec)
        r_rev = pipeline.process_single_email(mail_rev)

    assert r_skip.outcome_status == "skipped"
    assert r_skip.destination_folder == FOLDER_IGNORED
    assert r_sec.outcome_status == "security_blocked"
    assert r_sec.destination_folder == FOLDER_QUARANTINE
    assert r_rev.outcome_status == "review_required"
    assert r_rev.destination_folder is None
    assert gmail.sent == []
    assert gmail.moved == [
        ("51", FOLDER_IGNORED, "INBOX", True),
        ("52", FOLDER_QUARANTINE, "INBOX", True),
    ]


def test_processed_emails_concurrent_claims_have_single_winner_against_postgres(
    test_settings: Settings,
    db_engine,
    clean_tables,
) -> None:
    """Real PostgreSQL concurrency test verifying unique message_id claim race."""
    app = create_app(test_settings, auto_init_db=False)
    barrier = threading.Barrier(2)
    payload = {
        "message_id": "<concurrent-claim-1@example.com>",
        "imap_uid": "901",
        "mailbox_folder": "INBOX",
        "sender_email": "Maria@Example.com",
        "subject": "Consulta",
    }

    def _attempt_claim() -> int:
        with TestClient(app) as client:
            barrier.wait(timeout=5)
            resp = client.post("/processed-emails/claim", json=payload)
            return resp.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_attempt_claim)
        f2 = pool.submit(_attempt_claim)
        statuses = sorted([f1.result(), f2.result()])

    assert statuses == [201, 409]


def test_dry_run_still_records_security_event_without_claiming_or_gmail_writes() -> None:
    api = _InMemoryMonitorApi()
    mail = _sample_email(uid="60", msg_id="<dry-sec@example.com>")
    gmail = _FakeGmailClient([mail])
    settings = Settings(_env_file=None, action_mode="dry_run", mark_as_seen=True)
    llm = _ScriptedModel(
        messages=iter(
            [
                AIMessage(content='{"intent": "inquiry", "suspicious_prompt_injection": false}'),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "c-inj",
                            "name": "find_client_by_email",
                            "args": {"email": "outro@example.com"},
                        }
                    ],
                ),
            ]
        )
    )

    with httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(api.handle)) as http:
        pipeline = EmailMonitorPipeline(settings, http, llm, gmail)
        report = pipeline.process_single_email(mail)

    assert report.outcome_status == "security_blocked"
    assert api.claimed == {}
    assert len(api.security_events) == 1
    assert gmail.sent == []
    assert gmail.drafts == []
    assert gmail.moved == []


def test_processed_emails_api_preserves_sent_on_error_patch_and_maps_fk_error_against_postgres(
    api_client: TestClient,
) -> None:
    claim = api_client.post(
        "/processed-emails/claim",
        json={"message_id": "<pg-patch-1@example.com>", "sender_email": "Maria@Example.com"},
    )
    assert claim.status_code == 201
    row_id = claim.json()["id"]

    # Non-existent appointment_id FK violation must not return 409
    bad_fk = api_client.patch(
        f"/processed-emails/{row_id}",
        json={"appointment_id": 999999},
    )
    assert bad_fk.status_code == 422

    # Record sent status
    sent_resp = api_client.patch(
        f"/processed-emails/{row_id}",
        json={"outcome_status": "sent", "reply_subject": "Re: Consulta"},
    )
    assert sent_resp.status_code == 200
    assert sent_resp.json()["outcome_status"] == "sent"

    # Follow-up organization error patch without outcome_status preserves sent
    err_resp = api_client.patch(
        f"/processed-emails/{row_id}",
        json={"error_message": "IMAP MOVE failed"},
    )
    assert err_resp.status_code == 200
    assert err_resp.json()["outcome_status"] == "sent"
    assert err_resp.json()["error_message"] == "IMAP MOVE failed"
