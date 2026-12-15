"""Scheduling rules, CRUD operations, and client-appointment associations."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from email_monitor.config import Settings
from email_monitor.db import Appointment, Client, ClientAppointment
from email_monitor.schemas import (
    AppointmentClientLinkCreate,
    AppointmentClientLinkUpdate,
    AppointmentCreate,
    AppointmentUpdate,
    AvailabilityRead,
    TimeSlotRead,
)
from email_monitor.services.clients import get_client
from email_monitor.services.exceptions import (
    ConflictError,
    DomainValidationError,
    NotFoundError,
)


def _to_clinic_tz(dt: datetime, settings: Settings) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=settings.tz)
    return dt.astimezone(settings.tz)


def validate_business_hours(start: datetime, end: datetime, settings: Settings) -> tuple[datetime, datetime]:
    """Validate slot bounds against configured work days and business hours."""
    local_start = _to_clinic_tz(start, settings)
    local_end = _to_clinic_tz(end, settings)

    if local_end <= local_start:
        raise DomainValidationError("end_time must be strictly after start_time.")

    if local_start.date() != local_end.date():
        raise DomainValidationError("Appointments must start and end on the same calendar day.")

    if local_start.weekday() not in settings.work_day_numbers:
        raise DomainValidationError("Selected date is outside configured work days.")

    if local_start.time() < settings.start_time or local_end.time() > settings.end_time:
        raise DomainValidationError(
            f"Appointment must fall within business hours ({settings.business_hours_start} - {settings.business_hours_end})."
        )

    return local_start.astimezone(timezone.utc), local_end.astimezone(timezone.utc)


def _load_appointment_with_clients(session: Session, appointment_id: int) -> Appointment:
    stmt = (
        select(Appointment)
        .where(Appointment.id == appointment_id)
        .options(selectinload(Appointment.client_links).selectinload(ClientAppointment.client))
    )
    appointment = session.scalar(stmt)
    if appointment is None:
        raise NotFoundError(f"Appointment {appointment_id} not found.")
    return appointment


def create_appointment(
    session: Session,
    payload: AppointmentCreate,
    settings: Settings,
) -> Appointment:
    """Create a consultation and strictly associate existing client_ids."""
    end_dt = payload.end_time
    if end_dt is None:
        end_dt = payload.start_time + timedelta(minutes=settings.appointment_duration_minutes)

    utc_start, utc_end = validate_business_hours(payload.start_time, end_dt, settings)

    unique_client_ids = list(dict.fromkeys(payload.client_ids))
    if unique_client_ids:
        found_ids = set(
            session.scalars(select(Client.id).where(Client.id.in_(unique_client_ids))).all()
        )
        missing = [cid for cid in unique_client_ids if cid not in found_ids]
        if missing:
            raise NotFoundError(f"Clients not found for client_ids: {missing}")

    appointment = Appointment(
        title=payload.title.strip(),
        reason=payload.reason,
        start_time=utc_start,
        end_time=utc_end,
        status=payload.status,
        source_message_id=payload.source_message_id,
        notes=payload.notes,
    )
    session.add(appointment)

    try:
        session.flush()
        for idx, cid in enumerate(unique_client_ids):
            session.add(
                ClientAppointment(
                    client_id=cid,
                    appointment_id=appointment.id,
                    role="primary" if idx == 0 else "participant",
                )
            )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError("Time slot overlaps an existing active appointment.") from exc

    return _load_appointment_with_clients(session, appointment.id)


def get_appointment(session: Session, appointment_id: int) -> Appointment:
    """Fetch one appointment with linked clients."""
    return _load_appointment_with_clients(session, appointment_id)


def list_appointments(
    session: Session,
    *,
    status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    client_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Appointment]:
    """List appointments with optional status, date window, and client filters."""
    stmt = (
        select(Appointment)
        .options(selectinload(Appointment.client_links).selectinload(ClientAppointment.client))
        .order_by(Appointment.start_time.asc())
        .limit(limit)
        .offset(offset)
    )
    if status:
        stmt = stmt.where(Appointment.status == status)
    if date_from:
        stmt = stmt.where(Appointment.end_time > date_from)
    if date_to:
        stmt = stmt.where(Appointment.start_time < date_to)
    if client_id is not None:
        stmt = stmt.join(ClientAppointment).where(ClientAppointment.client_id == client_id)

    return list(session.scalars(stmt).unique().all())


def update_appointment(
    session: Session,
    appointment_id: int,
    payload: AppointmentUpdate,
    settings: Settings,
) -> Appointment:
    """Update appointment fields or reschedule, revalidating business hours & overlaps."""
    appointment = _load_appointment_with_clients(session, appointment_id)
    updates = payload.model_dump(exclude_unset=True)

    new_start = updates.get("start_time", appointment.start_time)
    new_end = updates.get("end_time", appointment.end_time)
    if "start_time" in updates and "end_time" not in updates:
        duration = appointment.end_time - appointment.start_time
        new_end = new_start + duration

    new_status = updates.get("status", appointment.status)
    if new_status != "cancelled" and ("start_time" in updates or "end_time" in updates or "status" in updates):
        utc_start, utc_end = validate_business_hours(new_start, new_end, settings)
        appointment.start_time = utc_start
        appointment.end_time = utc_end

    if "title" in updates and updates["title"] is not None:
        appointment.title = updates["title"].strip()
    if "reason" in updates:
        appointment.reason = updates["reason"]
    if "status" in updates and updates["status"] is not None:
        appointment.status = updates["status"]
    if "notes" in updates:
        appointment.notes = updates["notes"]

    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError("New time slot overlaps an existing active appointment.") from exc

    return _load_appointment_with_clients(session, appointment.id)


def cancel_appointment(session: Session, appointment_id: int) -> Appointment:
    """Soft-delete an appointment by setting status='cancelled'."""
    appointment = _load_appointment_with_clients(session, appointment_id)
    if appointment.status != "cancelled":
        appointment.status = "cancelled"
        session.commit()
    return _load_appointment_with_clients(session, appointment.id)


def link_client_to_appointment(
    session: Session,
    appointment_id: int,
    payload: AppointmentClientLinkCreate,
) -> ClientAppointment:
    """Associate an existing client with an appointment."""
    _load_appointment_with_clients(session, appointment_id)
    get_client(session, payload.client_id)

    link = ClientAppointment(
        client_id=payload.client_id,
        appointment_id=appointment_id,
        role=payload.role,
    )
    session.add(link)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(
            f"Client {payload.client_id} is already linked to appointment {appointment_id}."
        ) from exc

    stmt = (
        select(ClientAppointment)
        .where(ClientAppointment.id == link.id)
        .options(selectinload(ClientAppointment.client))
    )
    return session.scalar(stmt)  # type: ignore[return-value]


def update_client_appointment_link(
    session: Session,
    appointment_id: int,
    client_id: int,
    payload: AppointmentClientLinkUpdate,
) -> ClientAppointment:
    """Update the role of an existing client-appointment link."""
    stmt = (
        select(ClientAppointment)
        .where(
            ClientAppointment.appointment_id == appointment_id,
            ClientAppointment.client_id == client_id,
        )
        .options(selectinload(ClientAppointment.client))
    )
    link = session.scalar(stmt)
    if link is None:
        raise NotFoundError(
            f"Link between appointment {appointment_id} and client {client_id} not found."
        )
    link.role = payload.role
    session.commit()
    session.refresh(link)
    return link


def unlink_client_from_appointment(
    session: Session,
    appointment_id: int,
    client_id: int,
) -> None:
    """Remove association between a client and an appointment."""
    stmt = select(ClientAppointment).where(
        ClientAppointment.appointment_id == appointment_id,
        ClientAppointment.client_id == client_id,
    )
    link = session.scalar(stmt)
    if link is None:
        raise NotFoundError(
            f"Link between appointment {appointment_id} and client {client_id} not found."
        )
    session.delete(link)
    session.commit()


def list_appointment_clients(session: Session, appointment_id: int) -> list[ClientAppointment]:
    """List all client links for a given appointment."""
    appointment = _load_appointment_with_clients(session, appointment_id)
    return list(appointment.client_links)


def get_availability(session: Session, settings: Settings, target_date: date) -> AvailabilityRead:
    """Compute available and booked slots for a given date in clinic timezone."""
    duration = timedelta(minutes=settings.appointment_duration_minutes)
    day_start_local = datetime.combine(target_date, settings.start_time, tzinfo=settings.tz)
    day_end_local = datetime.combine(target_date, settings.end_time, tzinfo=settings.tz)

    booked_rows = list(
        session.scalars(
            select(Appointment)
            .where(
                Appointment.status != "cancelled",
                Appointment.end_time > day_start_local.astimezone(timezone.utc),
                Appointment.start_time < day_end_local.astimezone(timezone.utc),
            )
            .order_by(Appointment.start_time.asc())
        ).all()
    )

    booked_slots = [
        TimeSlotRead(
            start_time=_to_clinic_tz(row.start_time, settings),
            end_time=_to_clinic_tz(row.end_time, settings),
        )
        for row in booked_rows
    ]

    available_slots: list[TimeSlotRead] = []
    if target_date.weekday() in settings.work_day_numbers:
        cursor = day_start_local
        while cursor + duration <= day_end_local:
            slot_end = cursor + duration
            overlaps = any(
                b.start_time < slot_end and b.end_time > cursor for b in booked_slots
            )
            if not overlaps:
                available_slots.append(TimeSlotRead(start_time=cursor, end_time=slot_end))
            cursor = slot_end

    return AvailabilityRead(
        date=target_date,
        timezone=settings.timezone,
        slot_duration_minutes=settings.appointment_duration_minutes,
        available_slots=available_slots,
        booked_slots=booked_slots,
    )
