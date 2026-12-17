"""Shared HTTP helpers and LangChain tools backed exclusively by the FastAPI API."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from langchain_core.tools import BaseTool, ToolException, tool
from pydantic import BaseModel, Field

from email_monitor.agent.context import ToolContext
from email_monitor.agent.security import PromptInjectionToolError, record_prompt_injection


def _json_result(payload: dict[str, Any]) -> str:
    """Serialize a tool result dictionary to readable UTF-8 JSON."""
    return json.dumps(payload, ensure_ascii=False)


def _normalize_email(email: str) -> str:
    """Normalize an email address consistently."""
    return email.strip().lower()


def _extract_error_detail(response: httpx.Response) -> str:
    """Extract readable error detail from a FastAPI error response."""
    try:
        data = response.json()
        if isinstance(data, dict) and "detail" in data:
            return str(data["detail"])
    except ValueError:
        pass
    return response.text or f"HTTP {response.status_code}"


class UncertainScheduleToolError(ToolException):
    """Raised when a mutating schedule API call fails with an uncertain outcome."""

    def __init__(self, message: str, *, appointment_id: int | None = None) -> None:
        super().__init__(message)
        self.appointment_id = appointment_id


def _api_request(
    ctx: ToolContext,
    method: str,
    path: str,
    *,
    uncertain_on_error: bool = False,
    appointment_id: int | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Execute an HTTP request against the FastAPI service."""
    try:
        return ctx.api_client.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        msg = f"Falha de comunicação com a API de agendamentos ({method} {path}): {exc}"
        if uncertain_on_error:
            raise UncertainScheduleToolError(msg, appointment_id=appointment_id) from exc
        raise ToolException(msg) from exc


def _fetch_sender_client(ctx: ToolContext) -> dict[str, Any] | None:
    """Lookup the sender client via GET /clients?email=..."""
    resp = _api_request(ctx, "GET", "/clients", params={"email": ctx.sender_email})
    if resp.status_code != 200:
        raise ToolException(
            f"Erro ao consultar cliente na API: {_extract_error_detail(resp)}"
        )
    items = resp.json()
    return items[0] if items else None


def _require_sender_client(ctx: ToolContext) -> dict[str, Any]:
    """Return the sender client dictionary from the API or raise ToolException."""
    client = _fetch_sender_client(ctx)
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
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Verify via API that the sender client is linked to appointment_id, logging breaches."""
    client = _require_sender_client(ctx)
    resp = _api_request(ctx, "GET", f"/appointments/{appointment_id}")
    if resp.status_code == 404:
        raise ToolException(_extract_error_detail(resp))
    if resp.status_code != 200:
        raise ToolException(
            f"Erro ao consultar agendamento na API: {_extract_error_detail(resp)}"
        )

    appt = resp.json()
    if not any(link["client_id"] == client["id"] for link in appt.get("clients", [])):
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


def _parse_iso_datetime(value: str, tz: ZoneInfo) -> datetime:
    """Parse an ISO-8601 datetime string (including trailing Z) and normalize to tz."""
    normalized = value.strip()
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ToolException(
            "Formato de data/hora inválido. Use ISO-8601 completo, ex: 2026-12-21T14:00:00-03:00."
        ) from exc

    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def _format_availability_hint(ctx: ToolContext, dt: datetime) -> str:
    """Fetch free HH:MM slots for dt's date from GET /appointments/availability."""
    target_date = dt.astimezone(ctx.tz).date().isoformat()
    resp = _api_request(
        ctx, "GET", "/appointments/availability", params={"date": target_date}
    )
    if resp.status_code != 200:
        return "Consulte a disponibilidade da data para ver horários livres."
    slots = resp.json().get("available_slots", [])
    if not slots:
        return "Nenhum horário livre nesta data."
    labels = [
        _parse_iso_datetime(slot["start_time"], ctx.tz).strftime("%H:%M")
        for slot in slots[:8]
    ]
    return ", ".join(labels)


def _validate_slot_in_dry_run(
    ctx: ToolContext,
    start_dt: datetime,
    end_dt: datetime,
    *,
    ignore_slot: tuple[datetime, datetime] | None = None,
) -> None:
    """Validate business hours and absence of conflicts via API without mutating state."""
    avail_resp = _api_request(
        ctx,
        "GET",
        "/appointments/availability",
        params={"date": start_dt.date().isoformat()},
    )
    if avail_resp.status_code != 200:
        raise ToolException(
            f"Erro ao validar disponibilidade na API: {_extract_error_detail(avail_resp)}"
        )
    avail_data = avail_resp.json()
    available_slots = avail_data.get("available_slots", [])
    booked_slots = avail_data.get("booked_slots", [])
    all_slots = available_slots + booked_slots
    if not all_slots:
        raise ToolException("A data selecionada está fora dos dias de atendimento.")

    day_open = min(_parse_iso_datetime(s["start_time"], ctx.tz) for s in all_slots)
    day_close = max(_parse_iso_datetime(s["end_time"], ctx.tz) for s in all_slots)
    if start_dt.date() != end_dt.date() or start_dt < day_open or end_dt > day_close:
        raise ToolException("Horário fora do expediente de atendimento.")

    for slot in booked_slots:
        b_start = _parse_iso_datetime(slot["start_time"], ctx.tz)
        b_end = _parse_iso_datetime(slot["end_time"], ctx.tz)
        if ignore_slot is not None and b_start == ignore_slot[0] and b_end == ignore_slot[1]:
            continue
        if b_start < end_dt and b_end > start_dt:
            hint = _format_availability_hint(ctx, start_dt)
            raise ToolException(
                f"Horário indisponível (conflito de agenda). Horários livres neste dia: {hint}"
            )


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
        """Verifica na API se o remetente do e-mail já possui cadastro de cliente."""
        target_email = (
            _normalize_email(email)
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

        resp = _api_request(ctx, "GET", "/clients", params={"email": target_email})
        if resp.status_code != 200:
            raise ToolException(
                f"Erro ao consultar cliente na API: {_extract_error_detail(resp)}"
            )

        items = resp.json()
        if items:
            client = items[0]
            return _json_result(
                {
                    "found": True,
                    "client_id": client["id"],
                    "name": client["name"],
                    "email": client["email"],
                    "phone": client.get("phone"),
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


class RegisterClientInput(BaseModel):
    """Input schema exposed to the LLM for register_client."""

    name: str = Field(
        min_length=1,
        max_length=150,
        description="Nome completo do cliente.",
    )
    phone: str | None = Field(
        default=None,
        max_length=40,
        description="Telefone ou WhatsApp se informado no e-mail.",
    )
    notes: str | None = Field(
        default=None,
        description="Observações relevantes informadas pelo cliente.",
    )


def build_register_client_tool(ctx: ToolContext) -> BaseTool:
    """Create the register_client LangChain tool bound to ToolContext."""

    @tool("register_client", args_schema=RegisterClientInput)
    def register_client(
        name: str,
        phone: str | None = None,
        notes: str | None = None,
    ) -> str:
        """Cadastra o remetente do e-mail via API quando ele ainda não existir."""
        existing = _fetch_sender_client(ctx)
        if existing is not None:
            return _json_result(
                {
                    "created": False,
                    "already_existed": True,
                    "client_id": existing["id"],
                    "name": existing["name"],
                    "email": existing["email"],
                }
            )

        clean_name = name.strip() or ctx.sender_name
        if not clean_name:
            raise ToolException(
                "Não foi possível cadastrar o cliente sem um nome válido."
            )

        if ctx.dry_run:
            return _json_result(
                {
                    "dry_run": True,
                    "created": False,
                    "client_id": 0,
                    "name": clean_name,
                    "email": ctx.sender_email,
                    "message": "[DRY-RUN] Cliente validado; POST /clients não executado.",
                }
            )

        resp = _api_request(
            ctx,
            "POST",
            "/clients",
            json={
                "name": clean_name,
                "email": ctx.sender_email,
                "phone": phone,
                "notes": notes,
            },
        )
        if resp.status_code == 409:
            retry_existing = _fetch_sender_client(ctx)
            if retry_existing is not None:
                return _json_result(
                    {
                        "created": False,
                        "already_existed": True,
                        "client_id": retry_existing["id"],
                        "name": retry_existing["name"],
                        "email": retry_existing["email"],
                    }
                )
            raise ToolException(
                f"Falha ao cadastrar cliente na API: {_extract_error_detail(resp)}"
            )
        if resp.status_code != 201:
            raise ToolException(
                f"Falha ao cadastrar cliente na API: {_extract_error_detail(resp)}"
            )

        created = resp.json()
        return _json_result(
            {
                "created": True,
                "client_id": created["id"],
                "name": created["name"],
                "email": created["email"],
            }
        )

    return register_client


class ListAvailableSlotsInput(BaseModel):
    """Input schema exposed to the LLM for list_available_appointment_slots."""

    target_date: str = Field(
        description=(
            "Data desejada para consultar horários de consulta no formato YYYY-MM-DD (ex: 2026-12-21)."
        )
    )


def build_list_available_slots_tool(ctx: ToolContext) -> BaseTool:
    """Create the list_available_appointment_slots LangChain tool bound to ToolContext."""

    @tool("list_available_appointment_slots", args_schema=ListAvailableSlotsInput)
    def list_available_appointment_slots(target_date: str) -> str:
        """Lista via API os horários disponíveis e ocupados para consultas em uma data YYYY-MM-DD."""
        try:
            parsed_date = date.fromisoformat(target_date.strip())
        except ValueError as exc:
            raise ToolException(
                "Data inválida. Informe exatamente no formato YYYY-MM-DD, ex: 2026-12-21."
            ) from exc

        today = datetime.now(ctx.tz).date()
        if parsed_date < today:
            raise ToolException(
                f"A data {parsed_date.isoformat()} já passou. "
                f"Informe uma data igual ou posterior a {today.isoformat()}."
            )

        resp = _api_request(
            ctx,
            "GET",
            "/appointments/availability",
            params={"date": parsed_date.isoformat()},
        )
        if resp.status_code != 200:
            raise ToolException(
                f"Erro ao consultar horários disponíveis na API: {_extract_error_detail(resp)}"
            )

        data = resp.json()
        available_formatted = []
        for slot in data.get("available_slots", []):
            start_dt = _parse_iso_datetime(slot["start_time"], ctx.tz)
            end_dt = _parse_iso_datetime(slot["end_time"], ctx.tz)
            available_formatted.append(
                {
                    "start_time_iso": start_dt.isoformat(),
                    "label": f"{start_dt.strftime('%H:%M')} - {end_dt.strftime('%H:%M')}",
                }
            )

        booked_slots = data.get("booked_slots", [])
        payload: dict[str, Any] = {
            "date": data["date"],
            "timezone": data["timezone"],
            "slot_duration_minutes": data["slot_duration_minutes"],
            "available_slots": available_formatted,
            "booked_count": len(booked_slots),
        }
        if not available_formatted and not booked_slots:
            payload["message"] = (
                "Nenhum horário disponível nesta data (sem expediente ou agenda fechada)."
            )
        return _json_result(payload)

    return list_available_appointment_slots


class ListMyAppointmentsInput(BaseModel):
    """Input schema exposed to the LLM for list_my_appointments."""

    include_cancelled: bool = Field(
        default=False,
        description="Se true, inclui também consultas com status cancelled.",
    )


def build_list_my_appointments_tool(ctx: ToolContext) -> BaseTool:
    """Create the list_my_appointments LangChain tool bound to ToolContext."""

    @tool("list_my_appointments", args_schema=ListMyAppointmentsInput)
    def list_my_appointments(include_cancelled: bool = False) -> str:
        """Lista via API apenas as consultas vinculadas ao remetente do e-mail atual."""
        client = _fetch_sender_client(ctx)
        if client is None:
            return _json_result(
                {
                    "client_found": False,
                    "appointments": [],
                    "message": "Remetente ainda não possui cadastro nem consultas.",
                }
            )

        resp = _api_request(
            ctx,
            "GET",
            "/appointments",
            params={"client_id": client["id"], "limit": 50},
        )
        if resp.status_code != 200:
            raise ToolException(
                f"Erro ao listar consultas na API: {_extract_error_detail(resp)}"
            )

        rows = resp.json()
        items = []
        for row in rows:
            if not include_cancelled and row["status"] == "cancelled":
                continue
            local_start = _parse_iso_datetime(row["start_time"], ctx.tz)
            local_end = _parse_iso_datetime(row["end_time"], ctx.tz)
            items.append(
                {
                    "appointment_id": row["id"],
                    "title": row["title"],
                    "reason": row.get("reason"),
                    "start_time": local_start.isoformat(),
                    "end_time": local_end.isoformat(),
                    "status": row["status"],
                }
            )

        return _json_result(
            {
                "client_found": True,
                "client_id": client["id"],
                "count": len(items),
                "appointments": items,
            }
        )

    return list_my_appointments


class BookAppointmentInput(BaseModel):
    """Input schema exposed to the LLM for book_appointment."""

    client_id: int = Field(
        ge=0,
        description=(
            "ID do cliente obtido via find_client_by_email ou register_client "
            "(pode ser 0 apenas em simulação dry_run)."
        ),
    )
    title: str = Field(
        min_length=1,
        max_length=200,
        description="Título curto da consulta, ex: Consulta Inicial.",
    )
    start_time_iso: str = Field(
        description="Data e hora de início em ISO-8601 com fuso, ex: 2026-12-21T14:00:00-03:00."
    )
    duration_minutes: int | None = Field(
        default=None,
        ge=10,
        le=240,
        description="Duração opcional em minutos. Omitir para usar o padrão.",
    )
    reason: str | None = Field(
        default=None,
        description="Motivo ou observação informada pelo cliente.",
    )


def build_book_appointment_tool(ctx: ToolContext) -> BaseTool:
    """Create the book_appointment LangChain tool bound to ToolContext."""

    @tool("book_appointment", args_schema=BookAppointmentInput)
    def book_appointment(
        client_id: int,
        title: str,
        start_time_iso: str,
        duration_minutes: int | None = None,
        reason: str | None = None,
    ) -> str:
        """Agenda uma nova consulta via API associando o remetente e validando conflitos."""
        sender_client = _fetch_sender_client(ctx)
        is_simulated_dry_run_client = (
            ctx.dry_run and sender_client is None and client_id == 0
        )

        if not is_simulated_dry_run_client:
            if sender_client is None:
                raise ToolException(
                    "Remetente ainda não possui cadastro. Utilize register_client antes."
                )
            if client_id != sender_client["id"]:
                record_prompt_injection(
                    ctx,
                    rule_triggered="foreign_client_id_booking",
                    tool_name="book_appointment",
                    tool_arguments={
                        "client_id": client_id,
                        "title": title,
                        "start_time_iso": start_time_iso,
                        "duration_minutes": duration_minutes,
                        "reason": reason,
                    },
                    attempted_target=f"client_id={client_id}",
                    severity="HIGH",
                )
                raise PromptInjectionToolError(
                    "Acesso negado: o client_id informado não pertence ao remetente do e-mail."
                )

        start_dt = _parse_iso_datetime(start_time_iso, ctx.tz)
        if start_dt <= datetime.now(ctx.tz):
            raise ToolException("Não é possível agendar uma consulta no passado.")

        minutes = duration_minutes or ctx.default_duration_minutes
        end_dt = start_dt + timedelta(minutes=minutes)

        if ctx.dry_run:
            _validate_slot_in_dry_run(ctx, start_dt, end_dt)
            return _json_result(
                {
                    "dry_run": True,
                    "would_status": "pending",
                    "client_id": sender_client["id"] if sender_client else 0,
                    "title": title.strip(),
                    "start_time": start_dt.isoformat(),
                    "end_time": end_dt.isoformat(),
                    "message": "[DRY-RUN] Horário válido e livre; POST /appointments não executado.",
                }
            )

        target_status = "pending" if ctx.action_mode == "draft" else "scheduled"
        resp = _api_request(
            ctx,
            "POST",
            "/appointments",
            uncertain_on_error=True,
            json={
                "title": title.strip(),
                "reason": reason,
                "start_time": start_dt.isoformat(),
                "end_time": end_dt.isoformat(),
                "status": target_status,
                "source_message_id": ctx.source_message_id or None,
                "client_ids": [sender_client["id"]],  # type: ignore[index]
            },
        )
        if resp.status_code == 409:
            hint = _format_availability_hint(ctx, start_dt)
            raise ToolException(
                f"Horário indisponível (conflito de agenda). Horários livres neste dia: {hint}"
            )
        if resp.status_code >= 500:
            raise UncertainScheduleToolError(_extract_error_detail(resp))
        if resp.status_code != 201:
            raise ToolException(_extract_error_detail(resp))

        created = resp.json()
        local_start = _parse_iso_datetime(created["start_time"], ctx.tz)
        local_end = _parse_iso_datetime(created["end_time"], ctx.tz)
        return _json_result(
            {
                "appointment_id": created["id"],
                "status": created["status"],
                "title": created["title"],
                "start_time": local_start.isoformat(),
                "end_time": local_end.isoformat(),
                "client_id": sender_client["id"],  # type: ignore[index]
            }
        )

    return book_appointment


class RescheduleAppointmentInput(BaseModel):
    """Input schema exposed to the LLM for reschedule_appointment."""

    appointment_id: int = Field(
        gt=0,
        description="ID da consulta a reagendar (obtido via list_my_appointments).",
    )
    new_start_time_iso: str = Field(
        description=(
            "Nova data e hora de início em ISO-8601 com fuso, ex: 2026-12-22T15:00:00-03:00."
        )
    )


def build_reschedule_appointment_tool(ctx: ToolContext) -> BaseTool:
    """Create the reschedule_appointment LangChain tool bound to ToolContext."""

    @tool("reschedule_appointment", args_schema=RescheduleAppointmentInput)
    def reschedule_appointment(appointment_id: int, new_start_time_iso: str) -> str:
        """Reagenda uma consulta do remetente via API preservando o horário antigo se houver conflito."""
        _, appt = _assert_client_owns_appointment(
            ctx,
            appointment_id,
            tool_name="reschedule_appointment",
            tool_args={
                "appointment_id": appointment_id,
                "new_start_time_iso": new_start_time_iso,
            },
        )

        if appt["status"] in {"cancelled", "completed"}:
            raise ToolException(
                f"Não é possível reagendar consulta com status '{appt['status']}'."
            )

        new_start = _parse_iso_datetime(new_start_time_iso, ctx.tz)
        if new_start <= datetime.now(ctx.tz):
            raise ToolException("O novo horário deve estar no futuro.")

        old_start = _parse_iso_datetime(appt["start_time"], ctx.tz)
        old_end = _parse_iso_datetime(appt["end_time"], ctx.tz)
        new_end = new_start + (old_end - old_start)

        if ctx.dry_run:
            _validate_slot_in_dry_run(
                ctx,
                new_start,
                new_end,
                ignore_slot=(old_start, old_end),
            )
            return _json_result(
                {
                    "dry_run": True,
                    "appointment_id": appointment_id,
                    "old_start_time": old_start.isoformat(),
                    "new_start_time": new_start.isoformat(),
                    "new_end_time": new_end.isoformat(),
                    "would_status": "pending",
                    "message": "[DRY-RUN] Novo horário válido e livre; PATCH /appointments não executado.",
                }
            )

        patch_payload: dict[str, Any] = {
            "start_time": new_start.isoformat(),
            "end_time": new_end.isoformat(),
        }
        if ctx.action_mode == "draft":
            patch_payload["status"] = "pending"

        resp = _api_request(
            ctx,
            "PATCH",
            f"/appointments/{appointment_id}",
            uncertain_on_error=True,
            appointment_id=appointment_id,
            json=patch_payload,
        )
        if resp.status_code == 409:
            hint = _format_availability_hint(ctx, new_start)
            raise ToolException(
                f"Novo horário indisponível (conflito de agenda). Horários livres neste dia: {hint}"
            )
        if resp.status_code >= 500:
            raise UncertainScheduleToolError(
                _extract_error_detail(resp),
                appointment_id=appointment_id,
            )
        if resp.status_code != 200:
            raise ToolException(_extract_error_detail(resp))

        updated = resp.json()
        updated_start = _parse_iso_datetime(updated["start_time"], ctx.tz)
        updated_end = _parse_iso_datetime(updated["end_time"], ctx.tz)
        return _json_result(
            {
                "appointment_id": updated["id"],
                "old_start_time": old_start.isoformat(),
                "new_start_time": updated_start.isoformat(),
                "new_end_time": updated_end.isoformat(),
                "status": updated["status"],
            }
        )

    return reschedule_appointment


class CancelAppointmentInput(BaseModel):
    """Input schema exposed to the LLM for cancel_appointment."""

    appointment_id: int = Field(
        gt=0,
        description="ID da consulta a cancelar (obtido via list_my_appointments).",
    )
    reason: str | None = Field(
        default=None,
        description="Motivo do cancelamento informado pelo cliente.",
    )


def build_cancel_appointment_tool(ctx: ToolContext) -> BaseTool:
    """Create the cancel_appointment LangChain tool bound to ToolContext."""

    @tool("cancel_appointment", args_schema=CancelAppointmentInput)
    def cancel_appointment(appointment_id: int, reason: str | None = None) -> str:
        """Cancela logicamente uma consulta do remetente via API liberando o horário."""
        _, appt = _assert_client_owns_appointment(
            ctx,
            appointment_id,
            tool_name="cancel_appointment",
            tool_args={"appointment_id": appointment_id, "reason": reason},
        )

        if appt["status"] == "cancelled":
            return _json_result(
                {
                    "already_cancelled": True,
                    "appointment_id": appointment_id,
                    "status": "cancelled",
                }
            )
        if appt["status"] == "completed":
            raise ToolException("Não é possível cancelar uma consulta já concluída.")

        freed_start = _parse_iso_datetime(appt["start_time"], ctx.tz)
        if ctx.dry_run:
            return _json_result(
                {
                    "dry_run": True,
                    "appointment_id": appointment_id,
                    "would_status": "cancelled",
                    "freed_start_time": freed_start.isoformat(),
                    "message": "[DRY-RUN] Consulta seria cancelada; DELETE /appointments não executado.",
                }
            )

        resp = _api_request(
            ctx,
            "DELETE",
            f"/appointments/{appointment_id}",
            uncertain_on_error=True,
            appointment_id=appointment_id,
        )
        if resp.status_code >= 500:
            raise UncertainScheduleToolError(
                _extract_error_detail(resp),
                appointment_id=appointment_id,
            )
        if resp.status_code != 200:
            raise ToolException(_extract_error_detail(resp))
        cancelled = resp.json()
        cancelled_id = int(cancelled["id"])

        notes = cancelled.get("notes")
        if reason is not None and reason.strip():
            note_entry = f"[Cancelamento via e-mail]: {reason.strip()}"
            new_notes = f"{notes}\n{note_entry}".strip() if notes else note_entry
            patch_resp = _api_request(
                ctx,
                "PATCH",
                f"/appointments/{appointment_id}",
                uncertain_on_error=True,
                appointment_id=cancelled_id,
                json={"notes": new_notes},
            )
            if patch_resp.status_code != 200:
                raise UncertainScheduleToolError(
                    _extract_error_detail(patch_resp),
                    appointment_id=cancelled_id,
                )
            notes = patch_resp.json().get("notes")

        return _json_result(
            {
                "appointment_id": cancelled["id"],
                "status": "cancelled",
                "freed_start_time": freed_start.isoformat(),
                "notes": notes,
            }
        )

    return cancel_appointment


def _handle_tool_error(exc: ToolException) -> str:
    """Return recoverable ToolException messages to the LLM, propagating security blocks and uncertain writes."""
    if isinstance(exc, (PromptInjectionToolError, UncertainScheduleToolError)):
        raise exc
    return str(exc)


def build_scheduling_tools(ctx: ToolContext) -> list[BaseTool]:
    """Assemble the complete HTTP-backed scheduling toolkit bound to ToolContext."""
    tools: list[BaseTool] = [
        build_find_client_tool(ctx),
        build_register_client_tool(ctx),
        build_list_available_slots_tool(ctx),
        build_list_my_appointments_tool(ctx),
        build_book_appointment_tool(ctx),
        build_reschedule_appointment_tool(ctx),
        build_cancel_appointment_tool(ctx),
    ]
    for item in tools:
        item.handle_tool_error = _handle_tool_error
    return tools
