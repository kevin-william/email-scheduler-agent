"""FastAPI routes for recording and inspecting security audit events."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from email_monitor.api.deps import get_db
from email_monitor.schemas import SecurityEventCreate, SecurityEventRead
from email_monitor.services import security as security_service

router = APIRouter(prefix="/security-events", tags=["security"])


@router.post("", response_model=SecurityEventRead, status_code=status.HTTP_201_CREATED)
def create_security_event_endpoint(
    payload: SecurityEventCreate,
    db: Session = Depends(get_db),
) -> SecurityEventRead:
    row = security_service.create_security_event(db, payload)
    return SecurityEventRead.model_validate(row)


@router.get("", response_model=list[SecurityEventRead])
def list_security_events_endpoint(
    sender_email: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[SecurityEventRead]:
    rows = security_service.list_security_events(
        db, sender_email=sender_email, limit=limit, offset=offset
    )
    return [SecurityEventRead.model_validate(row) for row in rows]
