"""Unit tests for OpenCode Go LangChain LLM factory and model catalog discovery."""

from __future__ import annotations

import httpx
import pytest

from email_monitor.agent import (
    LLMConfigurationError,
    ToolContext,
    build_chat_model,
    build_scheduling_tools,
    fetch_opencode_models,
)
from email_monitor.config import Settings


def test_settings_defaults_for_opencode_go_and_real_action_mode() -> None:
    settings = Settings(_env_file=None)
    assert settings.opencode_base_url == "https://opencode.ai/inference/go/openai/v1"
    assert settings.opencode_models_url == "https://opencode.ai/inference/go/v1/models"
    assert settings.opencode_model == "glm-5.3"
    assert settings.action_mode == "draft"


def test_settings_rejects_placeholder_keys_and_gmail_credentials() -> None:
    placeholder_llm = Settings(_env_file=None, opencode_api_key="changeme")
    with pytest.raises(ValueError, match="OPENCODE_API_KEY"):
        placeholder_llm.validate_llm_credentials()

    placeholder_gmail = Settings(
        _env_file=None,
        gmail_address="seu.email@gmail.com",
        gmail_app_password="xxxx-xxxx-xxxx-xxxx",
    )
    with pytest.raises(ValueError, match="GMAIL_ADDRESS"):
        placeholder_gmail.validate_gmail_credentials()

    placeholder_pw = Settings(
        _env_file=None,
        gmail_address="clinica@gmail.com",
        gmail_app_password="xxxx-xxxx-xxxx-xxxx",
    )
    with pytest.raises(ValueError, match="GMAIL_APP_PASSWORD"):
        placeholder_pw.validate_gmail_credentials()


def test_build_chat_model_requires_api_key() -> None:
    settings = Settings(
        _env_file=None,
        opencode_api_key="",
        opencode_base_url="https://opencode.ai/inference/go/openai/v1",
    )
    with pytest.raises(LLMConfigurationError, match="OPENCODE_API_KEY"):
        build_chat_model(settings)


def test_build_chat_model_configures_opencode_go_base_url_and_bind_tools() -> None:
    settings = Settings(
        _env_file=None,
        opencode_api_key="oc-test-key",
        opencode_base_url="https://opencode.ai/inference/go/openai/v1/",
        opencode_model="glm-5.3",
        llm_temperature=0.0,
        llm_timeout_seconds=45.0,
    )
    llm = build_chat_model(settings)
    assert llm.model_name == "glm-5.3"
    assert llm.openai_api_base == "https://opencode.ai/inference/go/openai/v1"
    assert llm.temperature == 0.0
    assert llm.request_timeout == 45.0

    with httpx.Client(transport=httpx.MockTransport(lambda _req: httpx.Response(200))) as dummy_http:
        tools = build_scheduling_tools(
            ToolContext(api_client=dummy_http, sender_email="user@example.com")
        )
        bound = llm.bind_tools(tools)
        assert len(bound.kwargs["tools"]) == 7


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
        opencode_api_key="oc-test-key",
        opencode_base_url="https://opencode.ai/inference/go/openai/v1",
        opencode_models_url="https://opencode.ai/inference/go/v1/models",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        models = fetch_opencode_models(settings, http_client=client)
    assert models == ["glm-5.3", "kimi-k2.5"]


def test_fetch_opencode_models_raises_on_http_error_without_exposing_key() -> None:
    secret = "oc-super-secret-key"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"Unauthorized for {secret}")

    settings = Settings(_env_file=None, opencode_api_key=secret)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(LLMConfigurationError, match="HTTP 401") as exc_info:
            fetch_opencode_models(settings, http_client=client)
    assert secret not in str(exc_info.value)


def test_fetch_opencode_models_requires_models_url() -> None:
    settings = Settings(_env_file=None, opencode_api_key="oc-test-key", opencode_models_url="  ")
    with pytest.raises(LLMConfigurationError, match="OPENCODE_MODELS_URL"):
        fetch_opencode_models(settings)
