"""FastAPI dependencies and ORM-to-schema serializers."""

from __future__ import annotations

from typing import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from email_monitor.config import Settings
from email_monitor.db import Appointment, Client, ClientAppointment
from email_monitor.schemas import (
    AppointmentRead,
    ClientAppointmentSummary,
    ClientDetailRead,
    LinkedClientRead,
)


def get_app_settings(request: Request) -> Settings:
    """Return Settings attached to FastAPI app state."""
    return request.app.state.settings


def get_db(request: Request) -> Iterator[Session]:
    """Yield a SQLAlchemy session from the app's session factory."""
    factory = request.app.state.session_factory
    session = factory()
    try:
        yield session
    finally:
        session.close()


def serialize_linked_client(link: ClientAppointment) -> LinkedClientRead:
    """Convert a ClientAppointment ORM link to LinkedClientRead."""
    return LinkedClientRead(
        client_id=link.client.id,
        name=link.client.name,
        email=link.client.email,
        phone=link.client.phone,
        role=link.role,  # type: ignore[arg-type]
        linked_at=link.created_at,
    )


def serialize_appointment(appointment: Appointment) -> AppointmentRead:
    """Convert an Appointment ORM row (with client_links) to AppointmentRead."""
    return AppointmentRead(
        id=appointment.id,
        title=appointment.title,
        reason=appointment.reason,
        start_time=appointment.start_time,
        end_time=appointment.end_time,
        status=appointment.status,  # type: ignore[arg-type]
        source_message_id=appointment.source_message_id,
        notes=appointment.notes,
        created_at=appointment.created_at,
        updated_at=appointment.updated_at,
        clients=[serialize_linked_client(link) for link in appointment.client_links],
    )


def serialize_client_detail(client: Client) -> ClientDetailRead:
    """Convert a Client ORM row (with appointment_links) to ClientDetailRead."""
    summaries = [
        ClientAppointmentSummary(
            appointment_id=link.appointment.id,
            title=link.appointment.title,
            start_time=link.appointment.start_time,
            end_time=link.appointment.end_time,
            status=link.appointment.status,  # type: ignore[arg-type]
            role=link.role,  # type: ignore[arg-type]
        )
        for link in client.appointment_links
    ]
    return ClientDetailRead(
        id=client.id,
        name=client.name,
        email=client.email,
        phone=client.phone,
        notes=client.notes,
        created_at=client.created_at,
        updated_at=client.updated_at,
        appointments=summaries,
    )
