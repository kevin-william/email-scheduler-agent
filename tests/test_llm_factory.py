"""Unit tests for Google GenAI & OpenAI-compatible LangChain LLM factory and model catalog discovery."""

from __future__ import annotations

import httpx
import pytest
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

from email_monitor.agent import (
    LLMConfigurationError,
    ToolContext,
    build_chat_model,
    build_scheduling_tools,
    fetch_google_models,
    fetch_llm_models,
    fetch_opencode_models,
)
from email_monitor.config import Settings


def test_settings_defaults_for_google_native_and_real_action_mode() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_provider == "google"
    assert settings.google_base_url == "https://generativelanguage.googleapis.com"
    assert settings.resolved_google_models_url == (
        "https://generativelanguage.googleapis.com/v1beta/models"
    )
    assert settings.action_mode == "draft"


def test_settings_rejects_placeholder_keys_and_gmail_credentials() -> None:
    placeholder_google = Settings(_env_file=None, google_api_key="your-google-api-key")
    with pytest.raises(ValueError, match="GOOGLE_API_KEY"):
        placeholder_google.validate_llm_credentials()

    placeholder_llm = Settings(
        _env_file=None,
        llm_provider="openai_compat",
        opencode_api_key="changeme",
    )
    with pytest.raises(ValueError, match="OPENCODE_API_KEY"):
        placeholder_llm.validate_llm_credentials()

    placeholder_gmail = Settings(
        _env_file=None,
        gmail_address="seu.email@gmail.com",
        gmail_app_password="xxxx-xxxx-xxxx-xxxx",
    )
    with pytest.raises(ValueError, match="GMAIL_ADDRESS"):
        placeholder_gmail.validate_gmail_credentials()


def test_build_chat_model_requires_google_api_key() -> None:
    settings = Settings(_env_file=None, llm_provider="google", google_api_key="")
    with pytest.raises(LLMConfigurationError, match="GOOGLE_API_KEY"):
        build_chat_model(settings)


def test_build_chat_model_configures_google_genai_and_bind_tools() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="google",
        google_api_key="google-test-key",
        google_base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        google_model="gemini-2.5-flash",
        llm_temperature=0.0,
        llm_timeout_seconds=45.0,
    )
    llm = build_chat_model(settings)
    assert isinstance(llm, ChatGoogleGenerativeAI)
    assert llm.model == "gemini-2.5-flash"
    assert llm.base_url == "https://generativelanguage.googleapis.com"
    assert llm.temperature == 0.0
    assert llm.timeout == 45.0

    with httpx.Client(transport=httpx.MockTransport(lambda _req: httpx.Response(200))) as dummy_http:
        tools = build_scheduling_tools(
            ToolContext(api_client=dummy_http, sender_email="user@example.com")
        )
        bound = llm.bind_tools(tools)
        assert len(bound.kwargs["tools"]) == 7


def test_build_chat_model_configures_openai_compat_backend() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="openai_compat",
        opencode_api_key="oc-test-key",
        opencode_base_url="https://opencode.ai/inference/go/openai/v1/",
        opencode_model="glm-5.3",
        llm_temperature=0.0,
        llm_timeout_seconds=45.0,
    )
    llm = build_chat_model(settings)
    assert isinstance(llm, ChatOpenAI)
    assert llm.model_name == "glm-5.3"
    assert llm.openai_api_base == "https://opencode.ai/inference/go/openai/v1"
    assert llm.temperature == 0.0
    assert llm.request_timeout == 45.0


def test_fetch_google_models_paginates_filters_generate_content_and_uses_header() -> None:
    seen_queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "google-test-key"
        assert "key=" not in str(request.url)
        seen_queries.append(request.url.query.decode("utf-8"))

        if request.url.params.get("pageToken") is None:
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "supportedGenerationMethods": ["generateContent", "countTokens"],
                        },
                        {
                            "name": "models/text-embedding-004",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ],
                    "nextPageToken": "page-2",
                },
            )

        assert request.url.params.get("pageToken") == "page-2"
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-4-hydrogen",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/gemini-2.5-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                ]
            },
        )

    settings = Settings(
        _env_file=None,
        llm_provider="google",
        google_api_key="google-test-key",
        google_base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        google_model="gemini-4-hydrogen",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        models = fetch_llm_models(settings, http_client=client)

    assert models == ["gemini-2.5-flash", "gemini-4-hydrogen"]
    assert seen_queries == ["", "pageToken=page-2"]


def test_fetch_google_models_redacts_secret_on_http_and_transport_errors() -> None:
    secret = "AIzaSySecretForUnitTestsOnly"

    def http_error_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text=f"Forbidden for {secret}")

    def transport_error_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"Connection failed using {secret}", request=request)

    settings = Settings(_env_file=None, llm_provider="google", google_api_key=secret)
    with httpx.Client(transport=httpx.MockTransport(http_error_handler)) as client:
        with pytest.raises(LLMConfigurationError, match="HTTP 403") as exc_info:
            fetch_google_models(settings, http_client=client)
    assert secret not in str(exc_info.value)

    with httpx.Client(transport=httpx.MockTransport(transport_error_handler)) as client:
        with pytest.raises(LLMConfigurationError, match="Failed to list Google models") as exc_info:
            fetch_google_models(settings, http_client=client)
    assert secret not in str(exc_info.value)


def test_fetch_opencode_models_uses_independent_models_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL("https://opencode.ai/inference/go/v1/models")
        assert request.headers["Authorization"] == "Bearer oc-test-key"
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "kimi-k2.5"},
                    {"id": "glm-5.3"},
                    {"id": "glm-5.3"},
                ],
            },
        )

    settings = Settings(
        _env_file=None,
        llm_provider="openai_compat",
        opencode_api_key="oc-test-key",
        opencode_base_url="https://opencode.ai/inference/go/openai/v1",
        opencode_models_url="https://opencode.ai/inference/go/v1/models",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        models = fetch_llm_models(settings, http_client=client)
    assert models == ["glm-5.3", "kimi-k2.5"]


def test_fetch_opencode_models_raises_on_http_error_without_exposing_key() -> None:
    secret = "oc-super-secret-key"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"Unauthorized for {secret}")

    settings = Settings(_env_file=None, llm_provider="openai_compat", opencode_api_key=secret)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(LLMConfigurationError, match="HTTP 401") as exc_info:
            fetch_opencode_models(settings, http_client=client)
    assert secret not in str(exc_info.value)


def test_fetch_opencode_models_requires_models_url() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="openai_compat",
        opencode_api_key="oc-test-key",
        opencode_models_url="  ",
    )
    with pytest.raises(LLMConfigurationError, match="OPENCODE_MODELS_URL"):
        fetch_opencode_models(settings)
