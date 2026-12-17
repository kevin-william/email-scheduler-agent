"""FastAPI routes for claiming and updating processed email records."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from email_monitor.api.deps import get_db
from email_monitor.schemas import (
    ProcessedEmailClaimCreate,
    ProcessedEmailRead,
    ProcessedEmailUpdate,
)
from email_monitor.services import processed_emails as processed_emails_service

router = APIRouter(prefix="/processed-emails", tags=["processed-emails"])


@router.post("/claim", response_model=ProcessedEmailRead, status_code=status.HTTP_201_CREATED)
def claim_processed_email_endpoint(
    payload: ProcessedEmailClaimCreate,
    db: Session = Depends(get_db),
) -> ProcessedEmailRead:
    row = processed_emails_service.claim_processed_email(db, payload)
    return ProcessedEmailRead.model_validate(row)


@router.patch("/{processed_email_id}", response_model=ProcessedEmailRead)
def update_processed_email_endpoint(
    processed_email_id: int,
    payload: ProcessedEmailUpdate,
    db: Session = Depends(get_db),
) -> ProcessedEmailRead:
    row = processed_emails_service.update_processed_email(db, processed_email_id, payload)
    return ProcessedEmailRead.model_validate(row)
