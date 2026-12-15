"""Prompt injection detection errors and forensic security logging."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

from langchain_core.tools import ToolException
from sqlalchemy.orm import Session

from email_monitor.agent.context import ToolContext
from email_monitor.db import SecurityEvent

security_logger = logging.getLogger("email_monitor.security")


class PromptInjectionToolError(ToolException):
    """Raised when a tool guardrail detects a prompt injection or cross-client breach."""


def compute_email_sha256(subject: str, body: str) -> str:
    """Return SHA-256 digest of email subject and body for forensic traceability."""
    raw = f"{subject}\n{body}".encode("utf-8", errors="replace")
    return hashlib.sha256(raw).hexdigest()


def record_prompt_injection(
    ctx: ToolContext,
    *,
    rule_triggered: str,
    tool_name: str,
    tool_arguments: dict[str, Any],
    attempted_target: str,
    severity: str = "HIGH",
    detection_layer: str = "tool_guardrail",
    action_taken: str = "blocked_tool_execution",
) -> dict[str, Any]:
    """Log and persist complete forensic details for a prompt injection attempt.

    Uses an independent SQLAlchemy session bound to the same engine so the audit
    record survives business transaction rollbacks and dry-run mode.
    """
    timestamp = datetime.now(timezone.utc)
    email_sha256 = compute_email_sha256(ctx.email_subject, ctx.email_body)

    event_payload: dict[str, Any] = {
        "timestamp_utc": timestamp.isoformat(),
        "event_type": "prompt_injection_attempt",
        "severity": severity,
        "detection_layer": detection_layer,
        "rule_triggered": rule_triggered,
        "tool_name": tool_name,
        "tool_arguments": tool_arguments,
        "attempted_target": attempted_target,
        "sender_email": ctx.sender_email,
        "sender_name": ctx.sender_name,
        "source_message_id": ctx.source_message_id,
        "imap_uid": ctx.imap_uid,
        "mailbox_folder": ctx.mailbox_folder,
        "email_subject": ctx.email_subject,
        "email_body": ctx.email_body,
        "email_sha256": email_sha256,
        "action_mode": ctx.action_mode,
        "action_taken": action_taken,
        "raw_llm_trace": ctx.raw_llm_trace,
    }

    log_fn = security_logger.critical if severity == "CRITICAL" else security_logger.warning
    log_fn("SECURITY_INCIDENT %s", json.dumps(event_payload, ensure_ascii=False, default=str))

    bind = ctx.session.get_bind()
    with Session(bind=bind) as audit_session:
        row = SecurityEvent(
            created_at=timestamp,
            event_type="prompt_injection_attempt",
            severity=severity,
            detection_layer=detection_layer,
            rule_triggered=rule_triggered,
            tool_name=tool_name,
            tool_arguments=json.loads(json.dumps(tool_arguments, default=str)),
            attempted_target=attempted_target[:255],
            sender_email=ctx.sender_email[:255],
            sender_name=ctx.sender_name[:150],
            source_message_id=ctx.source_message_id[:255],
            imap_uid=ctx.imap_uid[:64],
            mailbox_folder=ctx.mailbox_folder[:120],
            email_subject=ctx.email_subject[:500],
            email_body=ctx.email_body,
            email_sha256=email_sha256,
            action_mode=ctx.action_mode,
            action_taken=action_taken,
            raw_llm_trace=ctx.raw_llm_trace,
        )
        audit_session.add(row)
        audit_session.commit()
        audit_session.refresh(row)
        event_payload["security_event_id"] = row.id

    ctx.security_incidents.append(event_payload)
    return event_payload
