"""Email monitoring pipeline connecting GmailClient, LangGraph agent, and FastAPI."""

from __future__ import annotations

from typing import Any

import httpx
from gmail_client import GmailClient
from gmail_client.models import EmailMessageData
from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel

from email_monitor.agent.context import ToolContext
from email_monitor.agent.graph import AgentOutcome, run_scheduling_agent
from email_monitor.config import Settings

FOLDER_DRAFTS = "Consultas/Pendentes"
FOLDER_PROCESSED = "Consultas/Processados"
FOLDER_IGNORED = "Consultas/Ignorados"
FOLDER_QUARANTINE = "Consultas/Quarentena"


class EmailProcessReport(BaseModel):
    """Structured report for a single email processed by the monitor pipeline."""

    message_id: str
    uid: str
    sender_email: str
    subject: str
    action_mode: str
    outcome_status: str
    graph_status: str | None = None
    intent: str | None = None
    appointment_id: int | None = None
    reply_subject: str | None = None
    reply_body: str | None = None
    processed_email_id: int | None = None
    destination_folder: str | None = None
    error_message: str | None = None


def _default_reply_subject(original_subject: str) -> str:
    clean = original_subject.strip()
    if not clean:
        return "Re: Consulta"
    if clean.lower().startswith("re:"):
        return clean
    return f"Re: {clean}"


class EmailMonitorPipeline:
    """Orchestrates email fetching, deduplication claim, LangGraph execution, and Gmail dispatch."""

    def __init__(
        self,
        settings: Settings,
        api_client: httpx.Client,
        llm: BaseChatModel,
        gmail_client: GmailClient | None = None,
    ) -> None:
        self.settings = settings
        self.api_client = api_client
        self.llm = llm
        self.gmail_client = gmail_client

    def run_once(self, *, limit: int | None = None) -> list[EmailProcessReport]:
        """Fetch a batch of unread emails from Gmail and process each one."""
        if self.gmail_client is None:
            raise ValueError("GmailClient is required for run_once.")

        batch_limit = limit if limit is not None else self.settings.max_emails_per_poll
        emails = self.gmail_client.fetch_unread_emails(
            mailbox=self.settings.imap_mailbox,
            limit=batch_limit,
        )
        return [self.process_single_email(mail) for mail in emails]

    def process_single_email(self, mail: EmailMessageData) -> EmailProcessReport:
        """Process a single EmailMessageData according to the configured action_mode."""
        ctx = ToolContext(
            api_client=self.api_client,
            sender_email=mail.sender_email,
            sender_name=mail.sender_name,
            source_message_id=mail.message_id,
            imap_uid=mail.uid,
            mailbox_folder=mail.mailbox,
            email_subject=mail.subject,
            email_body=mail.body_text,
            timezone=self.settings.timezone,
            default_duration_minutes=self.settings.appointment_duration_minutes,
            action_mode=self.settings.action_mode,
        )

        if self.settings.action_mode == "dry_run":
            outcome = run_scheduling_agent(
                mail,
                ctx,
                self.llm,
                max_iterations=self.settings.llm_max_iterations,
            )
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode="dry_run",
                outcome_status=outcome.status,
                graph_status=outcome.status,
                intent=outcome.intent,
                appointment_id=outcome.appointment_id,
                reply_subject=_default_reply_subject(mail.subject) if outcome.reply_body else None,
                reply_body=outcome.reply_body,
            )

        claim_id, claim_error, is_duplicate = self._claim_email(mail)
        if is_duplicate:
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status="duplicate_skipped",
                error_message=claim_error,
            )
        if claim_id is None:
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status="review_required",
                error_message=claim_error,
            )

        outcome = run_scheduling_agent(
            mail,
            ctx,
            self.llm,
            max_iterations=self.settings.llm_max_iterations,
        )
        proposed_subject = _default_reply_subject(mail.subject) if outcome.reply_body else None

        pre_patch_err = self._patch_processed_email(
            claim_id,
            {
                "intent": outcome.intent,
                "appointment_id": outcome.appointment_id,
                "reply_subject": proposed_subject,
                "reply_body": outcome.reply_body,
            },
        )
        if pre_patch_err is not None:
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status="review_required",
                graph_status=outcome.status,
                intent=outcome.intent,
                appointment_id=outcome.appointment_id,
                reply_subject=proposed_subject,
                reply_body=outcome.reply_body,
                processed_email_id=claim_id,
                error_message=f"Failed to persist graph outcome before Gmail dispatch: {pre_patch_err}",
            )

        return self._dispatch_and_organize(
            mail=mail,
            claim_id=claim_id,
            outcome=outcome,
            proposed_subject=proposed_subject,
        )

    def _claim_email(self, mail: EmailMessageData) -> tuple[int | None, str | None, bool]:
        payload = {
            "message_id": mail.message_id,
            "imap_uid": mail.uid,
            "mailbox_folder": mail.mailbox,
            "sender_email": mail.sender_email,
            "subject": mail.subject[:500],
        }
        try:
            resp = self.api_client.post("/processed-emails/claim", json=payload)
        except httpx.HTTPError as exc:
            return None, f"HTTP error during claim: {exc}", False

        if resp.status_code == 409:
            return None, "Email already claimed.", True
        if resp.status_code != 201:
            return None, f"Failed to claim email (HTTP {resp.status_code}): {resp.text}", False
        return int(resp.json()["id"]), None, False

    def _patch_processed_email(self, claim_id: int, payload: dict[str, Any]) -> str | None:
        try:
            resp = self.api_client.patch(f"/processed-emails/{claim_id}", json=payload)
        except httpx.HTTPError as exc:
            return f"HTTP error during PATCH /processed-emails/{claim_id}: {exc}"
        if resp.status_code != 200:
            return f"PATCH /processed-emails/{claim_id} returned HTTP {resp.status_code}: {resp.text}"
        return None

    def _dispatch_and_organize(
        self,
        *,
        mail: EmailMessageData,
        claim_id: int,
        outcome: AgentOutcome,
        proposed_subject: str | None,
    ) -> EmailProcessReport:
        if outcome.status == "simulated":
            err = "Unexpected simulated outcome in real action mode."
            self._patch_processed_email(
                claim_id,
                {"outcome_status": "review_required", "error_message": err},
            )
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status="review_required",
                graph_status=outcome.status,
                intent=outcome.intent,
                appointment_id=outcome.appointment_id,
                processed_email_id=claim_id,
                error_message=err,
            )

        if outcome.status == "skipped":
            self._patch_processed_email(claim_id, {"outcome_status": "skipped"})
            org_err = self._organize_email(mail, FOLDER_IGNORED)
            if org_err:
                self._patch_processed_email(claim_id, {"error_message": org_err})
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status="skipped",
                graph_status=outcome.status,
                intent=outcome.intent,
                processed_email_id=claim_id,
                destination_folder=None if org_err else FOLDER_IGNORED,
                error_message=org_err,
            )

        if outcome.status == "security_blocked":
            self._patch_processed_email(claim_id, {"outcome_status": "security_blocked"})
            org_err = self._organize_email(mail, FOLDER_QUARANTINE)
            if org_err:
                self._patch_processed_email(claim_id, {"error_message": org_err})
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status="security_blocked",
                graph_status=outcome.status,
                intent=outcome.intent,
                appointment_id=outcome.appointment_id,
                processed_email_id=claim_id,
                destination_folder=None if org_err else FOLDER_QUARANTINE,
                error_message=org_err,
            )

        if outcome.status == "review_required" or not outcome.reply_body:
            err = None if outcome.status == "review_required" else "Missing reply body for dispatch."
            patch_data: dict[str, Any] = {"outcome_status": "review_required"}
            if err:
                patch_data["error_message"] = err
            self._patch_processed_email(claim_id, patch_data)
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status="review_required",
                graph_status=outcome.status,
                intent=outcome.intent,
                appointment_id=outcome.appointment_id,
                reply_subject=proposed_subject,
                reply_body=outcome.reply_body,
                processed_email_id=claim_id,
                error_message=err,
            )

        if self.gmail_client is None:
            err = "GmailClient is required to dispatch reply or draft."
            self._patch_processed_email(
                claim_id,
                {"outcome_status": "review_required", "error_message": err},
            )
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status="review_required",
                graph_status=outcome.status,
                intent=outcome.intent,
                appointment_id=outcome.appointment_id,
                processed_email_id=claim_id,
                error_message=err,
            )

        try:
            if self.settings.action_mode == "draft":
                send_result = self.gmail_client.save_draft_reply(
                    to_email=mail.sender_email,
                    subject=mail.subject,
                    body_text=outcome.reply_body,
                    original_message_id=mail.message_id,
                    original_references=mail.references,
                )
                delivery_status = "drafted"
                destination_folder = FOLDER_DRAFTS
            else:
                send_result = self.gmail_client.reply_email(
                    to_email=mail.sender_email,
                    subject=mail.subject,
                    body_text=outcome.reply_body,
                    original_message_id=mail.message_id,
                    original_references=mail.references,
                )
                delivery_status = "sent"
                destination_folder = FOLDER_PROCESSED
        except Exception as exc:
            err = f"Uncertain Gmail delivery outcome (no automatic retry): {exc}"
            self._patch_processed_email(
                claim_id,
                {"outcome_status": "review_required", "error_message": err},
            )
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status="review_required",
                graph_status=outcome.status,
                intent=outcome.intent,
                appointment_id=outcome.appointment_id,
                reply_subject=proposed_subject,
                reply_body=outcome.reply_body,
                processed_email_id=claim_id,
                error_message=err,
            )

        post_delivery_err = self._patch_processed_email(
            claim_id,
            {
                "outcome_status": delivery_status,
                "reply_subject": send_result.subject,
            },
        )
        if post_delivery_err is not None:
            return EmailProcessReport(
                message_id=mail.message_id,
                uid=mail.uid,
                sender_email=mail.sender_email,
                subject=mail.subject,
                action_mode=self.settings.action_mode,
                outcome_status=delivery_status,
                graph_status=outcome.status,
                intent=outcome.intent,
                appointment_id=outcome.appointment_id,
                reply_subject=send_result.subject,
                reply_body=outcome.reply_body,
                processed_email_id=claim_id,
                error_message=(
                    f"Gmail accepted delivery ({delivery_status}), but PATCH failed "
                    f"(claim kept for manual review): {post_delivery_err}"
                ),
            )

        org_err = self._organize_email(mail, destination_folder)
        if org_err:
            self._patch_processed_email(claim_id, {"error_message": org_err})
        else:
            self._patch_processed_email(claim_id, {"mailbox_folder": destination_folder})

        return EmailProcessReport(
            message_id=mail.message_id,
            uid=mail.uid,
            sender_email=mail.sender_email,
            subject=mail.subject,
            action_mode=self.settings.action_mode,
            outcome_status=delivery_status,
            graph_status=outcome.status,
            intent=outcome.intent,
            appointment_id=outcome.appointment_id,
            reply_subject=send_result.subject,
            reply_body=outcome.reply_body,
            processed_email_id=claim_id,
            destination_folder=None if org_err else destination_folder,
            error_message=org_err,
        )

    def _organize_email(self, mail: EmailMessageData, destination_folder: str) -> str | None:
        if self.gmail_client is None:
            return None
        try:
            if self.settings.mark_as_seen:
                self.gmail_client.mark_as_seen(mail.uid, mailbox=mail.mailbox)
            self.gmail_client.move_email(
                mail.uid,
                destination_folder,
                source_mailbox=mail.mailbox,
                create_destination=True,
            )
        except Exception as exc:
            return f"Gmail organization error ({destination_folder}): {exc}"
        return None
