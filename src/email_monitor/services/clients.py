"""CRUD service operations for clients."""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from email_monitor.db import Client, ClientAppointment
from email_monitor.schemas import ClientCreate, ClientUpdate
from email_monitor.services.exceptions import ConflictError, NotFoundError


def normalize_email(email: str) -> str:
    """Normalize email address for consistent uniqueness checks."""
    return email.strip().lower()


def create_client(session: Session, payload: ClientCreate) -> Client:
    """Create a new client, raising ConflictError if email already exists."""
    client = Client(
        name=payload.name.strip(),
        email=normalize_email(payload.email),
        phone=payload.phone.strip() if payload.phone else None,
        notes=payload.notes,
    )
    session.add(client)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(f"Client with email '{client.email}' already exists.") from exc
    session.refresh(client)
    return client


def get_client(session: Session, client_id: int, *, include_appointments: bool = False) -> Client:
    """Fetch a client by ID or raise NotFoundError."""
    stmt = select(Client).where(Client.id == client_id)
    if include_appointments:
        stmt = stmt.options(
            selectinload(Client.appointment_links).selectinload(ClientAppointment.appointment)
        )
    client = session.scalar(stmt)
    if client is None:
        raise NotFoundError(f"Client {client_id} not found.")
    return client


def get_client_by_email(session: Session, email: str) -> Client | None:
    """Fetch a client by normalized email, returning None if not registered."""
    normalized = normalize_email(email)
    return session.scalar(select(Client).where(Client.email == normalized))


def list_clients(
    session: Session,
    *,
    query: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Client]:
    """List clients with optional name/email substring filter."""
    stmt = select(Client).order_by(Client.id.asc()).limit(limit).offset(offset)
    if query:
        pattern = f"%{query.strip()}%"
        stmt = (
            select(Client)
            .where(or_(Client.name.ilike(pattern), Client.email.ilike(pattern)))
            .order_by(Client.id.asc())
            .limit(limit)
            .offset(offset)
        )
    return list(session.scalars(stmt).all())


def update_client(session: Session, client_id: int, payload: ClientUpdate) -> Client:
    """Partially update a client record."""
    client = get_client(session, client_id)
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        client.name = updates["name"].strip()
    if "email" in updates and updates["email"] is not None:
        client.email = normalize_email(updates["email"])
    if "phone" in updates:
        client.phone = updates["phone"].strip() if updates["phone"] else None
    if "notes" in updates:
        client.notes = updates["notes"]

    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(f"Client with email '{client.email}' already exists.") from exc
    session.refresh(client)
    return client


def delete_client(session: Session, client_id: int) -> None:
    """Delete a client and cascade its appointment association rows."""
    client = get_client(session, client_id)
    session.delete(client)
    session.commit()
