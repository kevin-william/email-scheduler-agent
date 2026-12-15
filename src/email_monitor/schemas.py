"""Pydantic request and response schemas for the CRUD API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AppointmentStatus = Literal["pending", "scheduled", "cancelled", "completed"]
ClientRole = Literal["primary", "companion", "participant"]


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
