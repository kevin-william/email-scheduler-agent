"""Pydantic request and response schemas for the CRUD API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AppointmentStatus = Literal["pending", "scheduled", "cancelled", "completed"]
ClientRole = Literal["primary", "companion", "participant"]
ProcessedEmailOutcomeStatus = Literal[
    "processing",
    "skipped",
    "security_blocked",
    "review_required",
    "drafted",
    "sent",
]


class ClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    email: str = Field(min_length=3, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    notes: str | None = None


class ClientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    email: str | None = Field(default=None, min_length=3, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    notes: str | None = None


class ClientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    phone: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class AppointmentClientLinkCreate(BaseModel):
    client_id: int = Field(gt=0)
    role: ClientRole = "primary"


class AppointmentClientLinkUpdate(BaseModel):
    role: ClientRole


class LinkedClientRead(BaseModel):
    client_id: int
    name: str
    email: str
    phone: str | None
    role: ClientRole
    linked_at: datetime


class AppointmentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    reason: str | None = None
    start_time: datetime
    end_time: datetime | None = None
    status: AppointmentStatus = "scheduled"
    source_message_id: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    client_ids: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_range(self) -> AppointmentCreate:
        if self.end_time is not None and self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class AppointmentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    reason: str | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    status: AppointmentStatus | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _validate_partial_range(self) -> AppointmentUpdate:
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class AppointmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    reason: str | None
    start_time: datetime
    end_time: datetime
    status: AppointmentStatus
    source_message_id: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
    clients: list[LinkedClientRead] = Field(default_factory=list)


class ClientAppointmentSummary(BaseModel):
    appointment_id: int
    title: str
    start_time: datetime
    end_time: datetime
    status: AppointmentStatus
    role: ClientRole


class ClientDetailRead(ClientRead):
    appointments: list[ClientAppointmentSummary] = Field(default_factory=list)


class TimeSlotRead(BaseModel):
    start_time: datetime
    end_time: datetime


class AvailabilityRead(BaseModel):
    date: date
    timezone: str
    slot_duration_minutes: int
    available_slots: list[TimeSlotRead]
    booked_slots: list[TimeSlotRead]


class SecurityEventCreate(BaseModel):
    event_type: str = Field(min_length=1, max_length=64)
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] = "HIGH"
    detection_layer: str = Field(min_length=1, max_length=40)
    rule_triggered: str = Field(min_length=1, max_length=80)
    tool_name: str = Field(min_length=1, max_length=80)
    tool_arguments: dict[str, Any] = Field(default_factory=dict)
    attempted_target: str = Field(min_length=1, max_length=255)
    sender_email: str = Field(min_length=1, max_length=255)
    sender_name: str = Field(default="", max_length=150)
    source_message_id: str = Field(default="", max_length=255)
    imap_uid: str = Field(default="", max_length=64)
    mailbox_folder: str = Field(default="", max_length=120)
    email_subject: str = Field(default="", max_length=500)
    email_body: str = ""
    email_sha256: str = Field(min_length=64, max_length=64)
    action_mode: Literal["dry_run", "draft", "auto_send"] = "draft"
    action_taken: str = Field(min_length=1, max_length=80)
    raw_llm_trace: str | None = None


class SecurityEventRead(SecurityEventCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class ProcessedEmailClaimCreate(BaseModel):
    message_id: str = Field(min_length=1, max_length=255)
    imap_uid: str | None = Field(default=None, max_length=64)
    mailbox_folder: str | None = Field(default=None, max_length=120)
    sender_email: str | None = Field(default=None, max_length=255)
    subject: str | None = Field(default=None, max_length=500)


class ProcessedEmailUpdate(BaseModel):
    intent: str | None = Field(default=None, max_length=50)
    outcome_status: ProcessedEmailOutcomeStatus | None = None
    appointment_id: int | None = Field(default=None, gt=0)
    reply_subject: str | None = Field(default=None, max_length=500)
    reply_body: str | None = None
    error_message: str | None = None
    mailbox_folder: str | None = Field(default=None, max_length=120)


class ProcessedEmailRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    message_id: str
    imap_uid: str | None
    mailbox_folder: str | None
    sender_email: str | None
    subject: str | None
    intent: str | None
    outcome_status: str
    appointment_id: int | None
    reply_subject: str | None
    reply_body: str | None
    error_message: str | None
    processed_at: datetime
