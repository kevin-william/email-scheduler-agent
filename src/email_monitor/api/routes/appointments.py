"""FastAPI CRUD routes for appointments, availability, and client associations."""

from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from email_monitor.api.deps import (
    get_app_settings,
    get_db,
    serialize_appointment,
    serialize_linked_client,
)
from email_monitor.config import Settings
from email_monitor.schemas import (
    AppointmentClientLinkCreate,
    AppointmentClientLinkUpdate,
    AppointmentCreate,
    AppointmentRead,
    AppointmentStatus,
    AppointmentUpdate,
    AvailabilityRead,
    LinkedClientRead,
)
from email_monitor.services import appointments as appointment_service

router = APIRouter(prefix="/appointments", tags=["appointments"])


@router.get("/availability", response_model=AvailabilityRead)
def check_availability_endpoint(
    target_date: date = Query(alias="date", description="Data no formato YYYY-MM-DD"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AvailabilityRead:
    return appointment_service.get_availability(db, settings, target_date)


@router.post("", response_model=AppointmentRead, status_code=status.HTTP_201_CREATED)
def create_appointment_endpoint(
    payload: AppointmentCreate,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AppointmentRead:
    appointment = appointment_service.create_appointment(db, payload, settings)
    return serialize_appointment(appointment)


@router.get("", response_model=list[AppointmentRead])
def list_appointments_endpoint(
    appointment_status: AppointmentStatus | None = Query(default=None, alias="status"),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    client_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[AppointmentRead]:
    rows = appointment_service.list_appointments(
        db,
        status=appointment_status,
        date_from=date_from,
        date_to=date_to,
        client_id=client_id,
        limit=limit,
        offset=offset,
    )
    return [serialize_appointment(row) for row in rows]


@router.get("/{appointment_id}", response_model=AppointmentRead)
def get_appointment_endpoint(
    appointment_id: int,
    db: Session = Depends(get_db),
) -> AppointmentRead:
    appointment = appointment_service.get_appointment(db, appointment_id)
    return serialize_appointment(appointment)


@router.patch("/{appointment_id}", response_model=AppointmentRead)
def update_appointment_endpoint(
    appointment_id: int,
    payload: AppointmentUpdate,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AppointmentRead:
    appointment = appointment_service.update_appointment(db, appointment_id, payload, settings)
    return serialize_appointment(appointment)


@router.delete("/{appointment_id}", response_model=AppointmentRead)
def delete_appointment_endpoint(
    appointment_id: int,
    db: Session = Depends(get_db),
) -> AppointmentRead:
    """Soft-delete an appointment by setting status='cancelled'."""
    appointment = appointment_service.cancel_appointment(db, appointment_id)
    return serialize_appointment(appointment)


@router.get("/{appointment_id}/clients", response_model=list[LinkedClientRead])
def list_appointment_clients_endpoint(
    appointment_id: int,
    db: Session = Depends(get_db),
) -> list[LinkedClientRead]:
    links = appointment_service.list_appointment_clients(db, appointment_id)
    return [serialize_linked_client(link) for link in links]


@router.post(
    "/{appointment_id}/clients",
    response_model=LinkedClientRead,
    status_code=status.HTTP_201_CREATED,
)
def link_client_endpoint(
    appointment_id: int,
    payload: AppointmentClientLinkCreate,
    db: Session = Depends(get_db),
) -> LinkedClientRead:
    link = appointment_service.link_client_to_appointment(db, appointment_id, payload)
    return serialize_linked_client(link)


@router.patch("/{appointment_id}/clients/{client_id}", response_model=LinkedClientRead)
def update_client_link_endpoint(
    appointment_id: int,
    client_id: int,
    payload: AppointmentClientLinkUpdate,
    db: Session = Depends(get_db),
) -> LinkedClientRead:
    link = appointment_service.update_client_appointment_link(
        db, appointment_id, client_id, payload
    )
    return serialize_linked_client(link)


@router.delete("/{appointment_id}/clients/{client_id}", status_code=status.HTTP_204_NO_CONTENT)
def unlink_client_endpoint(
    appointment_id: int,
    client_id: int,
    db: Session = Depends(get_db),
) -> Response:
    appointment_service.unlink_client_from_appointment(db, appointment_id, client_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
