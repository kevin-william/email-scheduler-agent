"""Prompt injection detection errors and forensic security logging via FastAPI."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from langchain_core.tools import ToolException

from email_monitor.agent.context import ToolContext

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
    """Log and persist complete forensic details for a prompt injection attempt via API."""
    timestamp = datetime.now(timezone.utc)
    email_sha256 = compute_email_sha256(ctx.email_subject, ctx.email_body)
    safe_tool_args = json.loads(json.dumps(tool_arguments, default=str))

    api_payload: dict[str, Any] = {
        "event_type": "prompt_injection_attempt",
        "severity": severity,
        "detection_layer": detection_layer,
        "rule_triggered": rule_triggered,
        "tool_name": tool_name,
        "tool_arguments": safe_tool_args,
        "attempted_target": attempted_target[:255],
        "sender_email": ctx.sender_email[:255],
        "sender_name": ctx.sender_name[:150],
        "source_message_id": ctx.source_message_id[:255],
        "imap_uid": ctx.imap_uid[:64],
        "mailbox_folder": ctx.mailbox_folder[:120],
        "email_subject": ctx.email_subject[:500],
        "email_body": ctx.email_body,
        "email_sha256": email_sha256,
        "action_mode": ctx.action_mode,
        "action_taken": action_taken,
        "raw_llm_trace": ctx.raw_llm_trace,
    }

    event_payload = {
        "timestamp_utc": timestamp.isoformat(),
        **api_payload,
    }

    log_fn = security_logger.critical if severity == "CRITICAL" else security_logger.warning
    log_fn("SECURITY_INCIDENT %s", json.dumps(event_payload, ensure_ascii=False, default=str))

    try:
        resp = ctx.api_client.post("/security-events", json=api_payload)
        if resp.status_code in {200, 201}:
            created = resp.json()
            event_payload["security_event_id"] = created.get("id")
        else:
            security_logger.error(
                "Failed to persist security event via API (status=%s): %s",
                resp.status_code,
                resp.text,
            )
    except httpx.HTTPError as exc:
        security_logger.error("HTTP error while persisting security event via API: %s", exc)

    ctx.security_incidents.append(event_payload)
    return event_payload
