"""CLI entrypoint for database init, FastAPI server, preflight, LLM checks, and email monitoring."""

from __future__ import annotations

import argparse
import signal
import sys
import threading
from typing import Sequence

import httpx
import uvicorn
from gmail_client import GmailClient

from email_monitor.agent.llm import build_chat_model
from email_monitor.config import Settings, get_settings
from email_monitor.db import create_db_engine, init_db
from email_monitor.monitor import EmailMonitorPipeline
from email_monitor.preflight import (
    PreflightError,
    build_gmail_config,
    run_preflight,
    verify_llm_access,
)


def _provider_label(settings: Settings) -> str:
    return "Google GenAI" if settings.llm_provider == "google" else "OpenAI-Compatível"


def _run_check_llm(settings: Settings) -> int:
    provider_label = _provider_label(settings)
    try:
        catalog_count, selected, ping_msg = verify_llm_access(
            settings,
            llm_factory=build_chat_model,
        )
    except PreflightError as exc:
        print(f"Falha na validação {provider_label}: {exc}", file=sys.stderr)
        return 1

    print(
        f"Catálogo {provider_label} consultado ({catalog_count} modelos). "
        f"Modelo '{selected}' presente no catálogo: sim."
    )
    print(f"Tool call 'ping' validada com sucesso (message={ping_msg!r}).")
    return 0


def _run_preflight(settings: Settings) -> int:
    provider_label = _provider_label(settings)
    try:
        report = run_preflight(settings, llm_factory=build_chat_model)
    except PreflightError as exc:
        print(f"Falha no preflight: {exc}", file=sys.stderr)
        return 1

    print(
        "Preflight aprovado: PostgreSQL OK | FastAPI OK | "
        f"{provider_label} ({report.llm_model}, {report.catalog_count} modelos) OK | "
        "Gmail IMAP/SMTP OK."
    )
    return 0


def _run_once(settings: Settings, *, limit: int | None) -> int:
    resolved_limit = limit if limit is not None else settings.max_emails_per_poll
    if resolved_limit <= 0:
        print("--limit deve ser um inteiro positivo.", file=sys.stderr)
        return 2

    gmail_client = GmailClient(build_gmail_config(settings))
    with httpx.Client(
        base_url=settings.api_base_url,
        timeout=settings.api_timeout_seconds,
    ) as api_client:
        try:
            run_preflight(
                settings,
                api_client=api_client,
                gmail_client=gmail_client,
                llm_factory=build_chat_model,
            )
        except PreflightError as exc:
            print(f"Falha no preflight antes de run-once: {exc}", file=sys.stderr)
            return 1

        llm = build_chat_model(settings)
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

    gmail_client = GmailClient(build_gmail_config(settings))
    with httpx.Client(
        base_url=settings.api_base_url,
        timeout=settings.api_timeout_seconds,
    ) as api_client:
        try:
            run_preflight(
                settings,
                api_client=api_client,
                gmail_client=gmail_client,
                llm_factory=build_chat_model,
            )
        except PreflightError as exc:
            print(f"Falha no preflight antes de watch: {exc}", file=sys.stderr)
            return 1

        llm = build_chat_model(settings)
        stop_event = threading.Event()

        def _handle_signal(_signum: int, _frame: object) -> None:
            stop_event.set()

        prev_sigint = signal.getsignal(signal.SIGINT)
        prev_sigterm = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

        try:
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
        "preflight",
        help="Validate real credentials and access to PostgreSQL, FastAPI, configured LLM provider, and Gmail",
    )

    subparsers.add_parser(
        "check-llm",
        help="Validate LLM provider model catalog membership and tool calling with a harmless ping tool",
    )

    run_once_parser = subparsers.add_parser(
        "run-once",
        help="Run preflight and process a single batch of unread Gmail messages",
    )
    run_once_parser.add_argument("--limit", type=int, default=None)

    watch_parser = subparsers.add_parser(
        "watch",
        help="Run preflight and continuously poll Gmail at the configured interval until SIGINT/SIGTERM",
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
    if args.command == "preflight":
        return _run_preflight(settings)
    if args.command == "check-llm":
        return _run_check_llm(settings)
    if args.command == "run-once":
        return _run_once(settings, limit=args.limit)
    if args.command == "watch":
        return _run_watch(settings, interval=args.interval)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
