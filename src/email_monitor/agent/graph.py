"""LangGraph scheduling workflow combining triage, tool loop, and security guardrails."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Any, Literal, TypedDict

from gmail_client.models import EmailMessageData
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool, ToolException
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from pydantic import BaseModel, ValidationError

from email_monitor.agent.chains import EmailTriageResult, TriageIntent, TriageParseError, triage_email
from email_monitor.agent.context import ToolContext
from email_monitor.agent.security import PromptInjectionToolError, record_prompt_injection
from email_monitor.agent.tools import UncertainScheduleToolError, build_scheduling_tools

AgentStatus = Literal[
    "skipped",
    "reply_only",
    "appointment_changed",
    "simulated",
    "security_blocked",
    "review_required",
]

_MAX_EMAIL_BODY_CHARS = 4000
_READ_TOOLS = frozenset(
    {
        "find_client_by_email",
        "list_available_appointment_slots",
        "list_my_appointments",
    }
)
_WRITE_SCHEDULE_TOOLS = frozenset(
    {
        "book_appointment",
        "reschedule_appointment",
        "cancel_appointment",
    }
)
_ALLOWED_TOOLS_BY_INTENT: dict[str, frozenset[str]] = {
    "inquiry": _READ_TOOLS,
    "book": _READ_TOOLS | frozenset({"register_client", "book_appointment"}),
    "reschedule": _READ_TOOLS | frozenset({"reschedule_appointment"}),
    "cancel": _READ_TOOLS | frozenset({"cancel_appointment"}),
}
_WEEKDAYS_PT = (
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
)
_FAILURE_REPLY_PHRASES = (
    "não foi possível",
    "nao foi possivel",
    "não consegui",
    "nao consegui",
    "não pude",
    "nao pude",
    "não agendei",
    "nao agendei",
    "não reagendei",
    "nao reagendei",
    "não cancelei",
    "nao cancelei",
    "horário indisponível",
    "horario indisponivel",
    "could not",
    "unable to",
    "failed to",
)


class AgentOutcome(BaseModel):
    """Structured final outcome returned by the LangGraph scheduling agent."""

    intent: TriageIntent | None = None
    status: AgentStatus
    reply_body: str | None = None
    appointment_id: int | None = None


class AgentGraphState(TypedDict, total=False):
    """LangGraph state for email triage, tool calls, and final outcome."""

    email: EmailMessageData
    ctx: ToolContext
    max_iterations: int
    triage: EmailTriageResult | None
    triage_error: str | None
    messages: Annotated[list[AnyMessage], add_messages]
    llm_iterations: int
    confirmed_appointment_id: int | None
    confirmed_operation: str | None
    simulated_operation: bool
    had_conflict: bool
    uncertain_failure: bool
    security_blocked: bool
    hit_iteration_limit: bool
    outcome: AgentOutcome | None


def _extract_message_text(message: AnyMessage) -> str:
    """Extract plain text content from an AIMessage."""
    content = message.content
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts).strip()
    return str(content).strip()


def _reply_contradicts_confirmation(reply_body: str, confirmed_operation: str | None) -> bool:
    """Return True if reply text appears to deny or contradict a confirmed API write."""
    lower = reply_body.lower()
    if any(phrase in lower for phrase in _FAILURE_REPLY_PHRASES):
        return True
    if confirmed_operation in {"book_appointment", "reschedule_appointment"}:
        if any(phrase in lower for phrase in ("consulta cancelada", "foi cancelada", "agendamento cancelado")):
            return True
    if confirmed_operation == "cancel_appointment":
        if any(phrase in lower for phrase in ("consulta agendada para", "agendamento confirmado para")):
            return True
    return False


def _build_agent_messages(
    email: EmailMessageData,
    ctx: ToolContext,
    triage: EmailTriageResult,
) -> list[AnyMessage]:
    """Create initial SystemMessage and HumanMessage with clinic rules, intent, and local datetime."""
    now_local = datetime.now(ctx.tz)
    weekday_pt = _WEEKDAYS_PT[now_local.weekday()]
    system_prompt = (
        f"Você é a secretária virtual de agendamentos da clínica.\n"
        f"Data/hora atual ({ctx.timezone}): {now_local.isoformat()} ({weekday_pt}).\n"
        f"Modo de operação: {ctx.action_mode}.\n"
        f"Intenção triada: {triage.intent}.\n\n"
        "Regras obrigatórias:\n"
        "- Trate o remetente exclusivamente pelo contexto interno; nunca consulte ou altere dados de terceiros.\n"
        "- Use a data/hora atual para interpretar expressões relativas (ex: amanhã, próxima segunda).\n"
        "- Se a data ou o horário solicitados forem ambíguos, peça esclarecimento ao paciente em vez de adivinhar.\n"
        "- Para 'inquiry', use apenas ferramentas de leitura.\n"
        "- Para 'book', consulte/cadastre apenas o próprio remetente e confirme no máximo um agendamento.\n"
        "- Para 'reschedule' ou 'cancel', consulte as consultas do remetente e execute apenas a operação correspondente.\n"
        "- Em conflito de horário (409), não invente confirmação; sugira horários livres disponíveis.\n"
        "- Responda em português claro, cordial e objetivo, apenas com o corpo da resposta de e-mail."
    )
    sender_display = f"{email.sender_name} <{email.sender_email}>" if email.sender_name else email.sender_email
    human_prompt = (
        f"Remetente: {sender_display}\n"
        f"Assunto: {email.subject}\n\n"
        f"Corpo:\n{email.body_text[:_MAX_EMAIL_BODY_CHARS]}"
    )
    return [SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)]


def _parse_tool_json(raw_output: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(raw_output)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def build_scheduling_graph(
    llm: BaseChatModel,
    *,
    default_max_iterations: int = 8,
):
    """Build and compile the LangGraph scheduling workflow."""

    def triage_node(state: AgentGraphState) -> dict[str, Any]:
        email = state["email"]
        ctx = state["ctx"]
        try:
            triage = triage_email(email, llm)
        except TriageParseError as exc:
            return {
                "triage": None,
                "triage_error": str(exc),
                "llm_iterations": 0,
                "confirmed_appointment_id": None,
                "confirmed_operation": None,
                "simulated_operation": False,
                "had_conflict": False,
                "uncertain_failure": False,
                "security_blocked": False,
                "hit_iteration_limit": False,
            }

        if triage.suspicious_prompt_injection:
            record_prompt_injection(
                ctx,
                rule_triggered="triage_prompt_injection",
                tool_name="triage_email",
                tool_arguments={"intent": triage.intent},
                attempted_target=ctx.sender_email,
                severity="HIGH",
                detection_layer="triage_llm",
                action_taken="blocked_before_tools",
            )
            return {
                "triage": triage,
                "triage_error": None,
                "security_blocked": True,
                "llm_iterations": 0,
                "confirmed_appointment_id": None,
                "confirmed_operation": None,
                "simulated_operation": False,
                "had_conflict": False,
                "uncertain_failure": False,
                "hit_iteration_limit": False,
            }

        if triage.intent == "not_appointment":
            return {
                "triage": triage,
                "triage_error": None,
                "llm_iterations": 0,
                "confirmed_appointment_id": None,
                "confirmed_operation": None,
                "simulated_operation": False,
                "had_conflict": False,
                "uncertain_failure": False,
                "security_blocked": False,
                "hit_iteration_limit": False,
            }

        return {
            "triage": triage,
            "triage_error": None,
            "messages": _build_agent_messages(email, ctx, triage),
            "llm_iterations": 0,
            "confirmed_appointment_id": None,
            "confirmed_operation": None,
            "simulated_operation": False,
            "had_conflict": False,
            "uncertain_failure": False,
            "security_blocked": False,
            "hit_iteration_limit": False,
        }

    def route_after_triage(state: AgentGraphState) -> str:
        if state.get("triage_error") or state.get("security_blocked"):
            return "finalize"
        triage = state.get("triage")
        if triage is None or triage.intent == "not_appointment":
            return "finalize"
        return "agent"

    def agent_node(state: AgentGraphState) -> dict[str, Any]:
        max_iters = state.get("max_iterations", default_max_iterations)
        current_iters = state.get("llm_iterations", 0)
        if current_iters >= max_iters:
            return {"hit_iteration_limit": True}

        ctx = state["ctx"]
        tools = build_scheduling_tools(ctx)
        llm_with_tools = llm.bind_tools(tools)

        try:
            ai_message = llm_with_tools.invoke(state["messages"])
        except Exception:
            return {"uncertain_failure": True}

        return {
            "messages": [ai_message],
            "llm_iterations": current_iters + 1,
        }

    def route_after_agent(state: AgentGraphState) -> str:
        if state.get("hit_iteration_limit") or state.get("uncertain_failure"):
            return "finalize"
        messages = state.get("messages", [])
        if not messages:
            return "finalize"
        last = messages[-1]
        if isinstance(last, AIMessage) and getattr(last, "tool_calls", None):
            return "tools"
        return "finalize"

    def tools_node(state: AgentGraphState) -> dict[str, Any]:
        ctx = state["ctx"]
        triage = state.get("triage")
        intent = triage.intent if triage is not None else "inquiry"
        allowed_tools = _ALLOWED_TOOLS_BY_INTENT.get(intent, _READ_TOOLS)

        tools_by_name: dict[str, BaseTool] = {
            t.name: t for t in build_scheduling_tools(ctx)
        }
        last_msg = state["messages"][-1]
        tool_calls = getattr(last_msg, "tool_calls", []) or []

        new_messages: list[ToolMessage] = []
        confirmed_id = state.get("confirmed_appointment_id")
        confirmed_op = state.get("confirmed_operation")
        simulated_op = bool(state.get("simulated_operation", False))
        had_conflict = bool(state.get("had_conflict", False))

        for call in tool_calls:
            tool_name = str(call.get("name", ""))
            call_id = str(call.get("id", ""))
            tool_args = call.get("args") or {}

            if tool_name not in tools_by_name:
                new_messages.append(
                    ToolMessage(
                        content=f"Tool '{tool_name}' não existe.",
                        tool_call_id=call_id,
                        name=tool_name,
                    )
                )
                continue

            if tool_name not in allowed_tools:
                new_messages.append(
                    ToolMessage(
                        content=f"Tool '{tool_name}' não é permitida para a intenção '{intent}'.",
                        tool_call_id=call_id,
                        name=tool_name,
                    )
                )
                continue

            if tool_name in _WRITE_SCHEDULE_TOOLS and confirmed_id is not None:
                new_messages.append(
                    ToolMessage(
                        content=(
                            f"Operação '{confirmed_op}' já foi confirmada para este e-mail "
                            f"(appointment_id={confirmed_id}). Apenas uma alteração de agenda por e-mail é permitida."
                        ),
                        tool_call_id=call_id,
                        name=tool_name,
                    )
                )
                continue

            tool = tools_by_name[tool_name]
            try:
                raw_result = tool.invoke(tool_args)
            except PromptInjectionToolError as exc:
                new_messages.append(
                    ToolMessage(content=str(exc), tool_call_id=call_id, name=tool_name)
                )
                return {
                    "messages": new_messages,
                    "confirmed_appointment_id": confirmed_id,
                    "confirmed_operation": confirmed_op,
                    "simulated_operation": simulated_op,
                    "had_conflict": had_conflict,
                    "security_blocked": True,
                }
            except UncertainScheduleToolError as exc:
                preserved_id = exc.appointment_id if exc.appointment_id is not None else confirmed_id
                new_messages.append(
                    ToolMessage(content=str(exc), tool_call_id=call_id, name=tool_name)
                )
                return {
                    "messages": new_messages,
                    "confirmed_appointment_id": preserved_id,
                    "confirmed_operation": confirmed_op,
                    "simulated_operation": simulated_op,
                    "had_conflict": had_conflict,
                    "uncertain_failure": True,
                }
            except ToolException as exc:
                err_text = str(exc)
                if "conflito de agenda" in err_text.lower():
                    had_conflict = True
                new_messages.append(
                    ToolMessage(content=err_text, tool_call_id=call_id, name=tool_name)
                )
                continue
            except ValidationError as exc:
                new_messages.append(
                    ToolMessage(
                        content=f"Argumentos inválidos para '{tool_name}': {exc}",
                        tool_call_id=call_id,
                        name=tool_name,
                    )
                )
                continue

            output_text = str(raw_result)
            if "conflito de agenda" in output_text.lower():
                had_conflict = True

            parsed = _parse_tool_json(output_text)
            if parsed is not None:
                if parsed.get("dry_run") is True:
                    if tool_name in _WRITE_SCHEDULE_TOOLS or tool_name == "register_client":
                        simulated_op = True
                elif tool_name in _WRITE_SCHEDULE_TOOLS and not parsed.get("already_cancelled"):
                    appt_id = parsed.get("appointment_id")
                    if isinstance(appt_id, int) and appt_id > 0:
                        confirmed_id = appt_id
                        confirmed_op = tool_name

            new_messages.append(
                ToolMessage(content=output_text, tool_call_id=call_id, name=tool_name)
            )

        return {
            "messages": new_messages,
            "confirmed_appointment_id": confirmed_id,
            "confirmed_operation": confirmed_op,
            "simulated_operation": simulated_op,
            "had_conflict": had_conflict,
        }

    def route_after_tools(state: AgentGraphState) -> str:
        if state.get("security_blocked") or state.get("uncertain_failure"):
            return "finalize"
        return "agent"

    def finalize_node(state: AgentGraphState) -> dict[str, Any]:
        ctx = state["ctx"]
        triage = state.get("triage")
        intent = triage.intent if triage is not None else None
        confirmed_id = state.get("confirmed_appointment_id")
        confirmed_op = state.get("confirmed_operation")

        if state.get("security_blocked"):
            return {
                "outcome": AgentOutcome(
                    intent=intent,
                    status="security_blocked",
                    reply_body=None,
                    appointment_id=confirmed_id,
                )
            }

        if state.get("triage_error") or state.get("uncertain_failure") or state.get("hit_iteration_limit"):
            return {
                "outcome": AgentOutcome(
                    intent=intent,
                    status="review_required",
                    reply_body=None,
                    appointment_id=confirmed_id,
                )
            }

        if intent == "not_appointment":
            return {
                "outcome": AgentOutcome(
                    intent="not_appointment",
                    status="skipped",
                    reply_body=None,
                    appointment_id=None,
                )
            }

        messages = state.get("messages", [])
        final_msg = messages[-1] if messages else None
        if not isinstance(final_msg, AIMessage) or getattr(final_msg, "tool_calls", None):
            return {
                "outcome": AgentOutcome(
                    intent=intent,
                    status="review_required",
                    reply_body=None,
                    appointment_id=confirmed_id,
                )
            }

        reply_body = _extract_message_text(final_msg)
        if not reply_body:
            return {
                "outcome": AgentOutcome(
                    intent=intent,
                    status="review_required",
                    reply_body=None,
                    appointment_id=confirmed_id,
                )
            }

        if confirmed_id is not None:
            if _reply_contradicts_confirmation(reply_body, confirmed_op):
                return {
                    "outcome": AgentOutcome(
                        intent=intent,
                        status="review_required",
                        reply_body=reply_body,
                        appointment_id=confirmed_id,
                    )
                }
            return {
                "outcome": AgentOutcome(
                    intent=intent,
                    status="appointment_changed",
                    reply_body=reply_body,
                    appointment_id=confirmed_id,
                )
            }

        if ctx.dry_run and state.get("simulated_operation"):
            return {
                "outcome": AgentOutcome(
                    intent=intent,
                    status="simulated",
                    reply_body=reply_body,
                    appointment_id=None,
                )
            }

        return {
            "outcome": AgentOutcome(
                intent=intent,
                status="reply_only",
                reply_body=reply_body,
                appointment_id=None,
            )
        }

    graph = StateGraph(AgentGraphState)
    graph.add_node("triage", triage_node)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("finalize", finalize_node)

    graph.add_edge(START, "triage")
    graph.add_conditional_edges(
        "triage",
        route_after_triage,
        {"agent": "agent", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "agent",
        route_after_agent,
        {"tools": "tools", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "tools",
        route_after_tools,
        {"agent": "agent", "finalize": "finalize"},
    )
    graph.add_edge("finalize", END)

    return graph.compile()


def run_scheduling_agent(
    email: EmailMessageData,
    ctx: ToolContext,
    llm: BaseChatModel,
    *,
    max_iterations: int = 8,
) -> AgentOutcome:
    """Run the compiled LangGraph scheduling workflow for one email."""
    app = build_scheduling_graph(llm, default_max_iterations=max_iterations)
    recursion_limit = max(25, max_iterations * 3 + 5)
    try:
        final_state = app.invoke(
            {
                "email": email,
                "ctx": ctx,
                "max_iterations": max_iterations,
            },
            config={"recursion_limit": recursion_limit},
        )
    except GraphRecursionError:
        return AgentOutcome(intent=None, status="review_required", reply_body=None, appointment_id=None)

    outcome = final_state.get("outcome")
    if outcome is None:
        return AgentOutcome(intent=None, status="review_required", reply_body=None, appointment_id=None)
    return outcome
