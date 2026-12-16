"""FastAPI CRUD routes for clients and their appointments."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from email_monitor.api.deps import get_db, serialize_appointment, serialize_client_detail
from email_monitor.schemas import (
    AppointmentRead,
    ClientCreate,
    ClientDetailRead,
    ClientRead,
    ClientUpdate,
)
from email_monitor.services import appointments as appointment_service
from email_monitor.services import clients as client_service

router = APIRouter(prefix="/clients", tags=["clients"])


@router.post("", response_model=ClientRead, status_code=status.HTTP_201_CREATED)
def create_client_endpoint(
    payload: ClientCreate,
    db: Session = Depends(get_db),
) -> ClientRead:
    client = client_service.create_client(db, payload)
    return ClientRead.model_validate(client)


@router.get("", response_model=list[ClientRead])
def list_clients_endpoint(
    q: str | None = Query(default=None, description="Filtro por nome ou e-mail"),
    email: str | None = Query(default=None, description="Filtro exato por e-mail"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ClientRead]:
    if email is not None and email.strip():
        found = client_service.get_client_by_email(db, email)
        return [ClientRead.model_validate(found)] if found is not None else []
    rows = client_service.list_clients(db, query=q, limit=limit, offset=offset)
    return [ClientRead.model_validate(row) for row in rows]


@router.get("/{client_id}", response_model=ClientDetailRead)
def get_client_endpoint(
    client_id: int,
    db: Session = Depends(get_db),
) -> ClientDetailRead:
    client = client_service.get_client(db, client_id, include_appointments=True)
    return serialize_client_detail(client)


@router.patch("/{client_id}", response_model=ClientRead)
def update_client_endpoint(
    client_id: int,
    payload: ClientUpdate,
    db: Session = Depends(get_db),
) -> ClientRead:
    client = client_service.update_client(db, client_id, payload)
    return ClientRead.model_validate(client)


@router.delete("/{client_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_client_endpoint(
    client_id: int,
    db: Session = Depends(get_db),
) -> Response:
    client_service.delete_client(db, client_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{client_id}/appointments", response_model=list[AppointmentRead])
def list_client_appointments_endpoint(
    client_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[AppointmentRead]:
    client_service.get_client(db, client_id)
    rows = appointment_service.list_appointments(
        db, client_id=client_id, limit=limit, offset=offset
    )
    return [serialize_appointment(row) for row in rows]
