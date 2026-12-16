"""Service operations for forensic security audit events."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from email_monitor.db import SecurityEvent
from email_monitor.schemas import SecurityEventCreate
from email_monitor.services.clients import normalize_email


def create_security_event(session: Session, payload: SecurityEventCreate) -> SecurityEvent:
    """Persist a forensic security event into PostgreSQL."""
    row = SecurityEvent(
        event_type=payload.event_type,
        severity=payload.severity,
        detection_layer=payload.detection_layer,
        rule_triggered=payload.rule_triggered,
        tool_name=payload.tool_name,
        tool_arguments=payload.tool_arguments,
        attempted_target=payload.attempted_target,
        sender_email=normalize_email(payload.sender_email),
        sender_name=payload.sender_name,
        source_message_id=payload.source_message_id,
        imap_uid=payload.imap_uid,
        mailbox_folder=payload.mailbox_folder,
        email_subject=payload.email_subject,
        email_body=payload.email_body,
        email_sha256=payload.email_sha256,
        action_mode=payload.action_mode,
        action_taken=payload.action_taken,
        raw_llm_trace=payload.raw_llm_trace,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def list_security_events(
    session: Session,
    *,
    sender_email: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[SecurityEvent]:
    """List recorded security events, newest first."""
    stmt = (
        select(SecurityEvent)
        .order_by(SecurityEvent.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if sender_email:
        stmt = (
            select(SecurityEvent)
            .where(SecurityEvent.sender_email == normalize_email(sender_email))
            .order_by(SecurityEvent.id.desc())
            .limit(limit)
            .offset(offset)
        )
    return list(session.scalars(stmt).all())
