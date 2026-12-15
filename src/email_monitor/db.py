"""SQLAlchemy 2.x PostgreSQL engine, session management, and ORM models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Engine,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint, JSONB
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class Client(Base):
    """Registered client / patient."""

    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    appointment_links: Mapped[list[ClientAppointment]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
    )


class Appointment(Base):
    """Scheduled consultation with PostgreSQL GiST exclusion constraint against overlaps."""

    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="scheduled", index=True)
    source_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    client_links: Mapped[list[ClientAppointment]] = relationship(
        back_populates="appointment",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint("end_time > start_time", name="ck_appointments_end_after_start"),
        CheckConstraint(
            "status IN ('pending', 'scheduled', 'cancelled', 'completed')",
            name="ck_appointments_valid_status",
        ),
        ExcludeConstraint(
            (func.tstzrange(start_time, end_time, "[)"), "&&"),
            where=text("status <> 'cancelled'"),
            using="gist",
            name="exclude_active_appointment_overlap",
        ),
    )


class ClientAppointment(Base):
    """Association table linking clients and appointments (many-to-many)."""

    __tablename__ = "client_appointments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    appointment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("appointments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(30), nullable=False, default="primary")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    client: Mapped[Client] = relationship(back_populates="appointment_links")
    appointment: Mapped[Appointment] = relationship(back_populates="client_links")

    __table_args__ = (
        UniqueConstraint("client_id", "appointment_id", name="uq_client_appointment"),
        CheckConstraint(
            "role IN ('primary', 'companion', 'participant')",
            name="ck_client_appointments_valid_role",
        ),
    )


class ProcessedEmail(Base):
    """Deduplication and audit log for processed Gmail messages."""

    __tablename__ = "processed_emails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    imap_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mailbox_folder: Mapped[str | None] = mapped_column(String(120), nullable=True)
    sender_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    intent: Mapped[str | None] = mapped_column(String(50), nullable=True)
    outcome_status: Mapped[str] = mapped_column(String(30), nullable=False, default="processing")
    appointment_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("appointments.id", ondelete="SET NULL"), nullable=True
    )
    reply_subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reply_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class SecurityEvent(Base):
    """Forensic audit log for prompt injection attempts and blocked actions."""

    __tablename__ = "security_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    detection_layer: Mapped[str] = mapped_column(String(40), nullable=False)
    rule_triggered: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    tool_arguments: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    attempted_target: Mapped[str] = mapped_column(String(255), nullable=False)
    sender_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    sender_name: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    source_message_id: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    imap_uid: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    mailbox_folder: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    email_subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    email_body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    email_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    action_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    action_taken: Mapped[str] = mapped_column(String(80), nullable=False)
    raw_llm_trace: Mapped[str | None] = mapped_column(Text, nullable=True)


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine for PostgreSQL."""
    return create_engine(database_url, pool_pre_ping=True)


def init_db(engine: Engine) -> None:
    """Ensure btree_gist extension exists and create all database tables."""
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
    Base.metadata.create_all(bind=engine)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a configured SQLAlchemy sessionmaker."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Yield a database session and guarantee cleanup."""
    session = factory()
    try:
        yield session
    finally:
        session.close()
