"""CLI entrypoint for database init, FastAPI server, LLM checks, and email monitoring."""

from __future__ import annotations

import argparse
import signal
import sys
import threading
from typing import Sequence
from uuid import uuid4

import httpx
import uvicorn
from gmail_client import GmailClient, GmailConfig
from gmail_client.models import EmailMessageData
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from pydantic import BaseModel, Field, ValidationError

from email_monitor.agent.llm import (
    LLMConfigurationError,
    build_chat_model,
    fetch_opencode_models,
)
from email_monitor.config import Settings, get_settings
from email_monitor.db import create_db_engine, init_db
from email_monitor.monitor import EmailMonitorPipeline


class _PingInput(BaseModel):
    """Schema for the harmless check-llm diagnostic tool."""

    message: str = Field(min_length=1, description="Mensagem curta de confirmacao.")


@tool("ping", args_schema=_PingInput)
def _ping_tool(message: str) -> str:
    """Tool inofensiva de diagnostico que apenas confirma o recebimento da mensagem."""
    return f"pong: {message}"


def _redact_secret(text: str, secret: str) -> str:
    clean = secret.strip()
    if clean:
        return text.replace(clean, "[REDACTED]")
    return text


def _build_gmail_config(settings: Settings) -> GmailConfig:
    return GmailConfig(
        email_address=settings.gmail_address,
        app_password=settings.gmail_app_password,
        imap_host=settings.imap_host,
        imap_port=settings.imap_port,
        smtp_host=settings.smtp_host,
        smtp_port=settings.smtp_port,
        smtp_use_ssl=settings.smtp_use_ssl,
        default_mailbox=settings.imap_mailbox,
    )


def _run_check_llm(settings: Settings) -> int:
    try:
        catalog = fetch_opencode_models(settings)
    except LLMConfigurationError as exc:
        print(f"Erro ao consultar catálogo OpenCode: {exc}", file=sys.stderr)
        return 1

    selected = settings.opencode_model.strip()
    in_catalog = selected in catalog
    print(
        f"Catálogo OpenCode consultado ({len(catalog)} modelos). "
        f"Modelo '{selected}' presente no catálogo: {'sim' if in_catalog else 'não'}."
    )

    try:
        llm = build_chat_model(settings)
        bound = llm.bind_tools([_ping_tool])
        response = bound.invoke(
            [HumanMessage(content="Chame a tool ping com message='ok'.")]
        )
    except LLMConfigurationError as exc:
        print(f"Erro de configuração LLM: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        safe = _redact_secret(str(exc), settings.opencode_api_key)
        print(f"Falha ao invocar modelo '{selected}': {safe}", file=sys.stderr)
        return 1

    if not isinstance(response, AIMessage):
        print("Resposta inesperada do modelo (esperado AIMessage).", file=sys.stderr)
        return 1

    tool_calls = getattr(response, "tool_calls", None) or []
    for call in tool_calls:
        if call.get("name") == "ping":
            try:
                validated = _PingInput.model_validate(call.get("args") or {})
            except ValidationError:
                continue
            print(f"Tool call 'ping' validada com sucesso (message={validated.message!r}).")
            return 0

    print(
        f"Modelo '{selected}' não retornou uma chamada válida à tool 'ping'.",
        file=sys.stderr,
    )
    return 1


def _run_simulate(
    settings: Settings,
    *,
    sender_email: str,
    subject: str,
    body: str,
) -> int:
    sim_settings = settings.model_copy(update={"action_mode": "dry_run"})
    try:
        llm = build_chat_model(sim_settings)
    except LLMConfigurationError as exc:
        print(f"Erro de configuração LLM: {exc}", file=sys.stderr)
        return 1

    synthetic_mail = EmailMessageData(
        uid="synthetic",
        mailbox=sim_settings.imap_mailbox,
        message_id=f"<simulate-{uuid4()}@synthetic.local>",
        sender_email=sender_email,
        subject=subject,
        body_text=body,
    )

    with httpx.Client(
        base_url=sim_settings.api_base_url,
        timeout=sim_settings.api_timeout_seconds,
    ) as api_client:
        pipeline = EmailMonitorPipeline(
            sim_settings,
            api_client,
            llm,
            gmail_client=None,
        )
        report = pipeline.process_single_email(synthetic_mail)

    print(f"Desfecho: {report.outcome_status}")
    print(f"Intenção: {report.intent or '-'}")
    print(f"Appointment ID: {report.appointment_id or '-'}")
    print(f"Resposta proposta:\n{report.reply_body or '(nenhuma)'}")
    return 0


def _run_once(settings: Settings, *, limit: int | None) -> int:
    resolved_limit = limit if limit is not None else settings.max_emails_per_poll
    if resolved_limit <= 0:
        print("--limit deve ser um inteiro positivo.", file=sys.stderr)
        return 2

    try:
        llm = build_chat_model(settings)
    except LLMConfigurationError as exc:
        print(f"Erro de configuração LLM: {exc}", file=sys.stderr)
        return 1

    gmail_client = GmailClient(_build_gmail_config(settings))
    with httpx.Client(
        base_url=settings.api_base_url,
        timeout=settings.api_timeout_seconds,
    ) as api_client:
        pipeline = EmailMonitorPipeline(
            settings,
            api_client,
            llm,
            gmail_client=gmail_client,
        )
        reports = pipeline.run_once(limit=resolved_limit)

    print(f"Lote concluído: {len(reports)} e-mail(s) processado(s).")
    for item in reports:
        print(
            f"- uid={item.uid} message_id={item.message_id} "
            f"status={item.outcome_status} intent={item.intent or '-'} "
            f"appointment_id={item.appointment_id or '-'}"
        )
    return 0


def _run_watch(settings: Settings, *, interval: int | None) -> int:
    resolved_interval = interval if interval is not None else settings.poll_interval_seconds
    if resolved_interval <= 0:
        print("--interval deve ser um inteiro positivo.", file=sys.stderr)
        return 2

    try:
        llm = build_chat_model(settings)
    except LLMConfigurationError as exc:
        print(f"Erro de configuração LLM: {exc}", file=sys.stderr)
        return 1

    stop_event = threading.Event()

    def _handle_signal(_signum: int, _frame: object) -> None:
        stop_event.set()

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    gmail_client = GmailClient(_build_gmail_config(settings))
    try:
        with httpx.Client(
            base_url=settings.api_base_url,
            timeout=settings.api_timeout_seconds,
        ) as api_client:
            pipeline = EmailMonitorPipeline(
                settings,
                api_client,
                llm,
                gmail_client=gmail_client,
            )
            while not stop_event.is_set():
                reports = pipeline.run_once(limit=settings.max_emails_per_poll)
                print(f"Ciclo watch: {len(reports)} e-mail(s) processado(s).")
                if stop_event.is_set():
                    break
                stop_event.wait(timeout=resolved_interval)
    finally:
        signal.signal(signal.SIGINT, prev_sigint)
        signal.signal(signal.SIGTERM, prev_sigterm)

    print("Watch encerrado com segurança.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Appointments API, DB & Email Monitor CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("db-init", help="Create btree_gist extension and database tables")

    serve_parser = subparsers.add_parser("serve", help="Run the FastAPI server with Uvicorn")
    serve_parser.add_argument("--host", default=None)
    serve_parser.add_argument("--port", type=int, default=None)
    serve_parser.add_argument("--reload", action="store_true")

    subparsers.add_parser(
        "check-llm",
        help="Validate OpenCode Go model catalog and tool calling with a harmless ping tool",
    )

    simulate_parser = subparsers.add_parser(
        "simulate",
        help="Run the LangGraph pipeline in dry_run mode with a synthetic email (no Gmail)",
    )
    simulate_parser.add_argument("--from", dest="sender_email", required=True)
    simulate_parser.add_argument("--subject", required=True)
    simulate_parser.add_argument("--body", required=True)

    run_once_parser = subparsers.add_parser(
        "run-once",
        help="Process a single batch of unread Gmail messages",
    )
    run_once_parser.add_argument("--limit", type=int, default=None)

    watch_parser = subparsers.add_parser(
        "watch",
        help="Continuously poll Gmail at the configured interval until SIGINT/SIGTERM",
    )
    watch_parser.add_argument("--interval", type=int, default=None)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    settings = get_settings()

    if args.command == "db-init":
        engine = create_db_engine(settings.database_url)
        init_db(engine)
        engine.dispose()
        print("Database initialized successfully.")
        return 0
    if args.command == "serve":
        uvicorn.run(
            "email_monitor.api.app:app",
            host=args.host or settings.api_host,
            port=args.port or settings.api_port,
            reload=args.reload,
        )
        return 0
    if args.command == "check-llm":
        return _run_check_llm(settings)
    if args.command == "simulate":
        return _run_simulate(
            settings,
            sender_email=args.sender_email,
            subject=args.subject,
            body=args.body,
        )
    if args.command == "run-once":
        return _run_once(settings, limit=args.limit)
    if args.command == "watch":
        return _run_watch(settings, interval=args.interval)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
