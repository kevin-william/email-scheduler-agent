"""Service operations for claiming and updating processed email records."""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from email_monitor.db import ProcessedEmail
from email_monitor.schemas import ProcessedEmailClaimCreate, ProcessedEmailUpdate
from email_monitor.services.clients import normalize_email
from email_monitor.services.exceptions import ConflictError, DomainValidationError, NotFoundError

_CONFIRMED_DELIVERY_STATUSES = frozenset({"drafted", "sent"})


def _is_unique_violation(exc: IntegrityError) -> bool:
    orig = exc.orig
    if orig is None:
        return False
    return getattr(orig, "pgcode", None) == "23505" or getattr(orig, "sqlstate", None) == "23505"


def claim_processed_email(
    session: Session,
    payload: ProcessedEmailClaimCreate,
) -> ProcessedEmail:
    """Atomically claim an email message_id with outcome_status='processing'."""
    row = ProcessedEmail(
        message_id=payload.message_id.strip(),
        imap_uid=payload.imap_uid.strip() if payload.imap_uid else None,
        mailbox_folder=payload.mailbox_folder.strip() if payload.mailbox_folder else None,
        sender_email=normalize_email(payload.sender_email) if payload.sender_email else None,
        subject=payload.subject,
        outcome_status="processing",
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if _is_unique_violation(exc):
            raise ConflictError(
                f"Email with message_id '{row.message_id}' has already been claimed."
            ) from exc
        raise DomainValidationError(f"Invalid processed email claim payload: {exc}") from exc
    session.refresh(row)
    return row


def update_processed_email(
    session: Session,
    processed_email_id: int,
    payload: ProcessedEmailUpdate,
) -> ProcessedEmail:
    """Update outcome, appointment link, reply text, or organization error on a claimed email."""
    row = session.get(ProcessedEmail, processed_email_id)
    if row is None:
        raise NotFoundError(f"ProcessedEmail {processed_email_id} not found.")

    updates = payload.model_dump(exclude_unset=True)

    if "intent" in updates:
        row.intent = updates["intent"]
    if "appointment_id" in updates:
        row.appointment_id = updates["appointment_id"]
    if "reply_subject" in updates:
        row.reply_subject = updates["reply_subject"]
    if "reply_body" in updates:
        row.reply_body = updates["reply_body"]
    if "error_message" in updates:
        row.error_message = updates["error_message"]
    if "mailbox_folder" in updates:
        row.mailbox_folder = updates["mailbox_folder"]

    if "outcome_status" in updates and updates["outcome_status"] is not None:
        new_status = updates["outcome_status"]
        # Never downgrade a confirmed delivery status when recording follow-up metadata/errors.
        if row.outcome_status not in _CONFIRMED_DELIVERY_STATUSES or new_status in _CONFIRMED_DELIVERY_STATUSES:
            row.outcome_status = new_status

    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if _is_unique_violation(exc):
            raise ConflictError("Duplicate key while updating processed email.") from exc
        raise DomainValidationError(
            f"Invalid processed email update payload (e.g. unknown appointment_id): {exc}"
        ) from exc
    session.refresh(row)
    return row
