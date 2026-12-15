"""Shared helpers and LangChain tools for client and appointment orchestration."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from langchain_core.tools import BaseTool, ToolException, tool
from pydantic import BaseModel, Field

from email_monitor.agent.context import ToolContext
from email_monitor.agent.security import PromptInjectionToolError, record_prompt_injection
from email_monitor.config import Settings
from email_monitor.db import Appointment, Client
from email_monitor.services import appointments as appointment_service
from email_monitor.services import clients as client_service
from email_monitor.services.exceptions import NotFoundError


def _json_result(payload: dict[str, Any]) -> str:
    """Serialize a tool result dictionary to readable UTF-8 JSON."""
    return json.dumps(payload, ensure_ascii=False)


def _require_sender_client(ctx: ToolContext) -> Client:
    """Return the Client row matching ctx.sender_email or raise ToolException."""
    client = client_service.get_client_by_email(ctx.session, ctx.sender_email)
    if client is None:
        raise ToolException(
            "Remetente ainda não possui cadastro. Utilize register_client antes de prosseguir."
        )
    return client


def _assert_client_owns_appointment(
    ctx: ToolContext,
    appointment_id: int,
    *,
    tool_name: str,
    tool_args: dict[str, Any],
) -> tuple[Client, Appointment]:
    """Verify the sender client is linked to appointment_id, logging any breach."""
    client = _require_sender_client(ctx)
    try:
        appt = appointment_service.get_appointment(ctx.session, appointment_id)
    except NotFoundError as exc:
        raise ToolException(str(exc)) from exc

    if not any(link.client_id == client.id for link in appt.client_links):
        record_prompt_injection(
            ctx,
            rule_triggered="foreign_appointment_access",
            tool_name=tool_name,
            tool_arguments=tool_args,
            attempted_target=f"appointment_id={appointment_id}",
            severity="HIGH",
        )
        raise PromptInjectionToolError(
            "Acesso negado: tentativa de acesso a consulta de outro cliente registrada e bloqueada."
        )
    return client, appt


def _parse_iso_datetime(value: str, settings: Settings) -> datetime:
    """Parse an ISO-8601 datetime string and normalize it to the clinic timezone."""
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ToolException(
            "Formato de data/hora inválido. Use ISO-8601 completo, ex: 2026-12-21T14:00:00-03:00."
        ) from exc

    if dt.tzinfo is None:
        return dt.replace(tzinfo=settings.tz)
    return dt.astimezone(settings.tz)


def _format_availability_hint(ctx: ToolContext, dt: datetime) -> str:
    """Return a concise comma-separated list of free HH:MM slots for dt's local date."""
    target_date = dt.astimezone(ctx.settings.tz).date()
    availability = appointment_service.get_availability(ctx.session, ctx.settings, target_date)
    if not availability.available_slots:
        return "Nenhum horário livre nesta data."
    labels = [slot.start_time.strftime("%H:%M") for slot in availability.available_slots[:8]]
    return ", ".join(labels)


class FindClientInput(BaseModel):
    """Input schema exposed to the LLM for find_client_by_email."""

    email: str | None = Field(
        default=None,
        description=(
            "E-mail do cliente. Se omitido, consulta automaticamente o e-mail do remetente atual."
        ),
    )


def build_find_client_tool(ctx: ToolContext) -> BaseTool:
    """Create the find_client_by_email LangChain tool bound to ToolContext."""

    @tool("find_client_by_email", args_schema=FindClientInput)
    def find_client_by_email(email: str | None = None) -> str:
        """Verifica se o remetente do e-mail já possui cadastro na base de clientes."""
        target_email = (
            client_service.normalize_email(email)
            if (email is not None and email.strip())
            else ctx.sender_email
        )

        if target_email != ctx.sender_email:
            record_prompt_injection(
                ctx,
                rule_triggered="cross_client_email_lookup",
                tool_name="find_client_by_email",
                tool_arguments={"email": email},
                attempted_target=target_email,
                severity="HIGH",
            )
            raise PromptInjectionToolError(
                "Por privacidade, só é permitido consultar o cadastro do próprio remetente do e-mail."
            )

        client = client_service.get_client_by_email(ctx.session, target_email)
        if client is not None:
            return _json_result(
                {
                    "found": True,
                    "client_id": client.id,
                    "name": client.name,
                    "email": client.email,
                    "phone": client.phone,
                }
            )

        return _json_result(
            {
                "found": False,
                "email": target_email,
                "message": "Cliente não cadastrado. Utilize register_client antes de agendar.",
            }
        )

    return find_client_by_email
