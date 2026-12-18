"""LangChain LLM factory and model catalog helpers for Google GenAI and OpenAI-compatible backends."""

from __future__ import annotations

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

from email_monitor.config import Settings, normalize_google_base_url


class LLMConfigurationError(ValueError):
    """Raised when LLM provider credentials or configuration are invalid."""


def _redact_secret(text: str, secret: str) -> str:
    """Remove secret occurrences from diagnostic messages."""
    clean_secret = secret.strip()
    if clean_secret:
        return text.replace(clean_secret, "[REDACTED]")
    return text


def build_chat_model(settings: Settings) -> BaseChatModel:
    """Instantiate the configured LangChain chat model for the active provider."""
    try:
        settings.validate_llm_credentials()
    except ValueError as exc:
        raise LLMConfigurationError(str(exc)) from exc

    if settings.llm_provider == "google":
        kwargs: dict[str, object] = {
            "model": settings.google_model.strip(),
            "google_api_key": settings.google_api_key.get_secret_value().strip(),
            "temperature": settings.llm_temperature,
            "timeout": settings.llm_timeout_seconds,
            "max_retries": 2,
        }
        base_url = normalize_google_base_url(settings.google_base_url)
        if base_url:
            kwargs["base_url"] = base_url
        return ChatGoogleGenerativeAI(**kwargs)  # type: ignore[arg-type]

    if settings.llm_provider == "openai_compat":
        return ChatOpenAI(
            model=settings.opencode_model.strip(),
            base_url=settings.opencode_base_url.strip().rstrip("/"),
            api_key=settings.opencode_api_key.get_secret_value().strip(),
            temperature=settings.llm_temperature,
            timeout=settings.llm_timeout_seconds,
        )

    raise LLMConfigurationError(f"Unsupported LLM provider: {settings.llm_provider!r}")


def fetch_google_models(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
) -> list[str]:
    """Fetch generateContent-capable model IDs from the native Google Gemini catalog."""
    try:
        settings.validate_llm_credentials()
    except ValueError as exc:
        raise LLMConfigurationError(str(exc)) from exc

    explicit_models_url = settings.google_models_url.strip()
    if explicit_models_url:
        models_url = explicit_models_url
    else:
        base_url = normalize_google_base_url(settings.google_base_url)
        models_url = f"{base_url}/v1beta/models" if base_url else ""
    if not models_url:
        raise LLMConfigurationError("GOOGLE_MODELS_URL or GOOGLE_BASE_URL must not be empty.")

    api_key = settings.google_api_key.get_secret_value().strip()
    headers = {"x-goog-api-key": api_key}

    def _collect(client: httpx.Client) -> list[str]:
        collected: set[str] = set()
        seen_tokens: set[str] = set()
        page_token: str | None = None

        while True:
            params = {"pageToken": page_token} if page_token else None
            try:
                response = client.get(models_url, headers=headers, params=params)
            except httpx.HTTPError as exc:
                safe_msg = _redact_secret(str(exc), api_key)
                raise LLMConfigurationError(
                    f"Failed to list Google models from {models_url}: {safe_msg}"
                ) from exc

            if response.status_code != 200:
                safe_body = _redact_secret(response.text, api_key)
                raise LLMConfigurationError(
                    f"Failed to list Google models (HTTP {response.status_code}): {safe_body}"
                )

            payload = response.json()
            items = payload.get("models", []) if isinstance(payload, dict) else []
            for item in items:
                if not isinstance(item, dict):
                    continue
                methods = item.get("supportedGenerationMethods") or []
                if "generateContent" not in methods:
                    continue
                name = str(item.get("name", "")).strip()
                if not name:
                    continue
                if name.startswith("models/"):
                    name = name[len("models/") :]
                if name:
                    collected.add(name)

            next_token = payload.get("nextPageToken") if isinstance(payload, dict) else None
            if not next_token or not isinstance(next_token, str) or next_token in seen_tokens:
                break
            seen_tokens.add(next_token)
            page_token = next_token

        return sorted(collected)

    if http_client is not None:
        return _collect(http_client)
    with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
        return _collect(client)


def fetch_opencode_models(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
) -> list[str]:
    """Fetch available model IDs from the OpenAI-compatible / OpenCode models catalog URL."""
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


def fetch_llm_models(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
) -> list[str]:
    """Fetch available model IDs from the active LLM provider catalog."""
    if settings.llm_provider == "google":
        return fetch_google_models(settings, http_client=http_client)
    if settings.llm_provider == "openai_compat":
        return fetch_opencode_models(settings, http_client=http_client)
    raise LLMConfigurationError(f"Unsupported LLM provider: {settings.llm_provider!r}")
