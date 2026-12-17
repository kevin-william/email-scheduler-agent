"""LangChain LLM factory and model catalog helpers for OpenCode Go."""

from __future__ import annotations

import httpx
from langchain_openai import ChatOpenAI

from email_monitor.config import Settings


class LLMConfigurationError(ValueError):
    """Raised when OpenCode LLM credentials or configuration are invalid."""


def _redact_secret(text: str, secret: str) -> str:
    """Remove secret occurrences from diagnostic messages."""
    clean_secret = secret.strip()
    if clean_secret:
        return text.replace(clean_secret, "[REDACTED]")
    return text


def build_chat_model(settings: Settings) -> ChatOpenAI:
    """Instantiate a ChatOpenAI client configured for OpenCode Go."""
    try:
        settings.validate_llm_credentials()
    except ValueError as exc:
        raise LLMConfigurationError(str(exc)) from exc

    return ChatOpenAI(
        model=settings.opencode_model.strip(),
        base_url=settings.opencode_base_url.strip().rstrip("/"),
        api_key=settings.opencode_api_key.get_secret_value().strip(),
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_seconds,
    )


def fetch_opencode_models(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
) -> list[str]:
    """Fetch available model IDs from the OpenCode Go models catalog URL."""
    try:
        settings.validate_llm_credentials()
    except ValueError as exc:
        raise LLMConfigurationError(str(exc)) from exc

    models_url = settings.opencode_models_url.strip()
    api_key = settings.opencode_api_key.get_secret_value().strip()
    headers = {"Authorization": f"Bearer {api_key}"}

    try:
        if http_client is not None:
            response = http_client.get(models_url, headers=headers)
        else:
            with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
                response = client.get(models_url, headers=headers)
    except httpx.HTTPError as exc:
        safe_msg = _redact_secret(str(exc), api_key)
        raise LLMConfigurationError(
            f"Failed to list OpenCode models from {models_url}: {safe_msg}"
        ) from exc

    if response.status_code != 200:
        safe_body = _redact_secret(response.text, api_key)
        raise LLMConfigurationError(
            f"Failed to list OpenCode models (HTTP {response.status_code}): {safe_body}"
        )

    payload = response.json()
    items = payload.get("data", []) if isinstance(payload, dict) else []
    model_ids = sorted(
        {str(item["id"]).strip() for item in items if isinstance(item, dict) and item.get("id")}
    )
    return model_ids
