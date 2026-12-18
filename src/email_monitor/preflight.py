"""Fail-fast preflight verification for database, FastAPI API, OpenCode Go, and Gmail."""

from __future__ import annotations

from typing import Callable

import httpx
from gmail_client import GmailClient, GmailConfig
from gmail_client.exceptions import GmailClientError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from email_monitor.agent.llm import (
    LLMConfigurationError,
    build_chat_model,
    fetch_llm_models,
)
from email_monitor.config import Settings
from email_monitor.db import create_db_engine


class PreflightError(RuntimeError):
    """Raised when required credentials or external service accesses fail preflight."""


class PreflightReport(BaseModel):
    """Summary of verified external dependencies before monitor execution."""

    database_ok: bool
    api_ok: bool
    llm_ok: bool
    llm_provider: str = "google"
    llm_model: str
    catalog_count: int
    gmail_ok: bool


class PingInput(BaseModel):
    """Schema for the harmless check-llm / preflight diagnostic tool."""

    message: str = Field(min_length=1, description="Mensagem curta de confirmacao.")


@tool("ping", args_schema=PingInput)
def ping_tool(message: str) -> str:
    """Tool inofensiva de diagnostico que apenas confirma o recebimento da mensagem."""
    return f"pong: {message}"


def redact_secret(text_value: str, secret: str) -> str:
    """Remove secret occurrences from diagnostic messages."""
    clean = secret.strip()
    if clean:
        return text_value.replace(clean, "[REDACTED]")
    return text_value


def build_gmail_config(settings: Settings) -> GmailConfig:
    """Build a GmailConfig instance from application settings."""
    return GmailConfig(
        email_address=settings.gmail_address.strip(),
        app_password=settings.gmail_app_password.get_secret_value().strip(),
        imap_host=settings.imap_host,
        imap_port=settings.imap_port,
        smtp_host=settings.smtp_host,
        smtp_port=settings.smtp_port,
        smtp_use_ssl=settings.smtp_use_ssl,
        default_mailbox=settings.imap_mailbox,
    )


def verify_database_access(settings: Settings) -> None:
    """Verify PostgreSQL connectivity and credentials using SELECT 1."""
    if not settings.database_url.strip():
        raise PreflightError("DATABASE_URL must be configured.")

    engine = create_db_engine(settings.database_url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        raise PreflightError(f"PostgreSQL access check failed: {exc}") from exc
    finally:
        engine.dispose()


def verify_api_access(
    settings: Settings,
    *,
    api_client: httpx.Client | None = None,
) -> None:
    """Verify FastAPI server reachability and DB health via GET /health."""
    if not settings.api_base_url.strip():
        raise PreflightError("API_BASE_URL must be configured.")

    timeout = min(settings.api_timeout_seconds, 10.0)
    try:
        if api_client is not None:
            response = api_client.get("/health")
        else:
            with httpx.Client(base_url=settings.api_base_url, timeout=timeout) as client:
                response = client.get("/health")
    except httpx.HTTPError as exc:
        raise PreflightError(
            f"FastAPI healthcheck failed for {settings.api_base_url}: {exc}"
        ) from exc

    if response.status_code != 200:
        raise PreflightError(
            f"FastAPI /health returned HTTP {response.status_code}: {response.text}"
        )
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise PreflightError(f"Unexpected FastAPI /health payload: {payload}")


def _provider_display_name(settings: Settings) -> str:
    return "Google GenAI" if settings.llm_provider == "google" else "OpenAI-Compatível"


def _selected_model_name(settings: Settings) -> str:
    if settings.llm_provider == "google":
        return settings.google_model.strip()
    return settings.opencode_model.strip()


def verify_llm_access(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    llm_factory: Callable[[Settings], BaseChatModel] = build_chat_model,
) -> tuple[int, str, str]:
    """Verify active LLM provider credentials, catalog membership, and real tool calling."""
    provider_label = _provider_display_name(settings)
    api_key = settings.active_llm_api_key
    try:
        settings.validate_llm_credentials()
        catalog = fetch_llm_models(settings, http_client=http_client)
    except (ValueError, LLMConfigurationError) as exc:
        safe = redact_secret(str(exc), api_key)
        raise PreflightError(f"{provider_label} preflight failed: {safe}") from exc

    selected = _selected_model_name(settings)
    if selected not in catalog:
        env_var = "GOOGLE_MODEL" if settings.llm_provider == "google" else "OPENCODE_MODEL"
        extra = " with generateContent support" if settings.llm_provider == "google" else ""
        raise PreflightError(
            f"Configured {env_var}='{selected}' is not available in the {provider_label} catalog"
            f"{extra} ({len(catalog)} models found)."
        )

    try:
        llm = llm_factory(settings)
        bound = llm.bind_tools([ping_tool])
        response = bound.invoke(
            [HumanMessage(content="Chame a tool ping com message='ok'.")]
        )
    except LLMConfigurationError as exc:
        safe = redact_secret(str(exc), api_key)
        raise PreflightError(f"{provider_label} configuration failed: {safe}") from exc
    except Exception as exc:
        safe = redact_secret(str(exc), api_key)
        raise PreflightError(
            f"Failed to invoke {provider_label} model '{selected}': {safe}"
        ) from exc

    if not isinstance(response, AIMessage):
        raise PreflightError("Unexpected model response during tool call verification (expected AIMessage).")

    for call in getattr(response, "tool_calls", None) or []:
        if call.get("name") == "ping":
            try:
                validated = PingInput.model_validate(call.get("args") or {})
            except ValidationError:
                continue
            return len(catalog), selected, validated.message

    raise PreflightError(
        f"Model '{selected}' did not return a valid 'ping' tool call."
    )


def verify_gmail_access(
    settings: Settings,
    *,
    gmail_client: GmailClient | None = None,
) -> None:
    """Verify real Gmail IMAP and SMTP credentials and authentication."""
    try:
        settings.validate_gmail_credentials()
    except ValueError as exc:
        raise PreflightError(str(exc)) from exc

    client = gmail_client or GmailClient(build_gmail_config(settings))
    try:
        client.verify_access()
    except GmailClientError as exc:
        raise PreflightError(f"Gmail IMAP/SMTP preflight failed: {exc}") from exc


def run_preflight(
    settings: Settings,
    *,
    api_client: httpx.Client | None = None,
    gmail_client: GmailClient | None = None,
    llm_http_client: httpx.Client | None = None,
    llm_factory: Callable[[Settings], BaseChatModel] = build_chat_model,
) -> PreflightReport:
    """Run all mandatory credential and live access checks before monitor startup."""
    try:
        settings.validate_runtime_credentials()
    except ValueError as exc:
        raise PreflightError(str(exc)) from exc

    verify_database_access(settings)
    verify_api_access(settings, api_client=api_client)
    catalog_count, model_name, _ping_msg = verify_llm_access(
        settings,
        http_client=llm_http_client,
        llm_factory=llm_factory,
    )
    verify_gmail_access(settings, gmail_client=gmail_client)

    return PreflightReport(
        database_ok=True,
        api_ok=True,
        llm_ok=True,
        llm_provider=settings.llm_provider,
        llm_model=model_name,
        catalog_count=catalog_count,
        gmail_ok=True,
    )
