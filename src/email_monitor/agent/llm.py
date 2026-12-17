"""LangChain LLM factory and model catalog helpers for OpenCode Go / Zen."""

from __future__ import annotations

import httpx
from langchain_openai import ChatOpenAI

from email_monitor.config import Settings


class LLMConfigurationError(ValueError):
    """Raised when OpenCode LLM credentials or configuration are invalid."""


def build_chat_model(settings: Settings) -> ChatOpenAI:
    """Instantiate a ChatOpenAI client configured for OpenCode Go / Zen."""
    try:
        settings.validate_llm_credentials()
    except ValueError as exc:
        raise LLMConfigurationError(str(exc)) from exc

    return ChatOpenAI(
        model=settings.opencode_model.strip(),
        base_url=settings.opencode_base_url.strip().rstrip("/"),
        api_key=settings.opencode_api_key.strip(),
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_seconds,
    )


def fetch_opencode_models(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
) -> list[str]:
    """Fetch available model IDs from the OpenCode Go / Zen /models endpoint."""
    try:
        settings.validate_llm_credentials()
    except ValueError as exc:
        raise LLMConfigurationError(str(exc)) from exc

    base_url = settings.opencode_base_url.strip().rstrip("/")
    headers = {"Authorization": f"Bearer {settings.opencode_api_key.strip()}"}

    if http_client is not None:
        response = http_client.get(f"{base_url}/models", headers=headers)
    else:
        with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
            response = client.get(f"{base_url}/models", headers=headers)

    if response.status_code != 200:
        raise LLMConfigurationError(
            f"Failed to list OpenCode models (HTTP {response.status_code}): {response.text}"
        )

    payload = response.json()
    items = payload.get("data", []) if isinstance(payload, dict) else []
    model_ids = sorted(
        {str(item["id"]).strip() for item in items if isinstance(item, dict) and item.get("id")}
    )
    return model_ids
