"""Shared HTTP helpers and LangChain tools backed exclusively by the FastAPI API."""

from __future__ import annotations

import json
from datetime import date, datetime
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


def _api_request(
    ctx: ToolContext,
    method: str,
    path: str,
    **kwargs: Any,
) -> httpx.Response:
    """Execute an HTTP request against the FastAPI service."""
    try:
        return ctx.api_client.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        raise ToolException(
            f"Falha de comunicação com a API de agendamentos ({method} {path}): {exc}"
        ) from exc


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
