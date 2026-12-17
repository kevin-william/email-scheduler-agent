"""Unit tests for OpenCode Go LangChain LLM factory and model catalog discovery."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from email_monitor.agent import (
    LLMConfigurationError,
    ToolContext,
    build_chat_model,
    build_scheduling_tools,
    fetch_opencode_models,
)
from email_monitor.config import Settings


def test_build_chat_model_requires_api_key() -> None:
    settings = Settings(opencode_api_key="", opencode_base_url="https://opencode.ai/zen/go/v1")
    with pytest.raises(LLMConfigurationError, match="OPENCODE_API_KEY"):
        build_chat_model(settings)


def test_build_chat_model_configures_opencode_go_base_url_and_bind_tools(
    api_client: TestClient,
) -> None:
    settings = Settings(
        opencode_api_key="oc-test-key",
        opencode_base_url="https://opencode.ai/zen/go/v1/",
        opencode_model="glm-5",
        llm_temperature=0.0,
        llm_timeout_seconds=45.0,
    )
    llm = build_chat_model(settings)
    assert llm.model_name == "glm-5"
    assert llm.openai_api_base == "https://opencode.ai/zen/go/v1"
    assert llm.temperature == 0.0
    assert llm.request_timeout == 45.0

    tools = build_scheduling_tools(
        ToolContext(api_client=api_client, sender_email="user@example.com")
    )
    bound = llm.bind_tools(tools)
    assert len(bound.kwargs["tools"]) == 7


def test_fetch_opencode_models_parses_catalog_with_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL("https://opencode.ai/zen/go/v1/models")
        assert request.headers["Authorization"] == "Bearer oc-test-key"
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "kimi-k2.5"},
                    {"id": "glm-5"},
                    {"id": "glm-5"},
                ],
            },
        )

    settings = Settings(
        opencode_api_key="oc-test-key",
        opencode_base_url="https://opencode.ai/zen/go/v1",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        models = fetch_opencode_models(settings, http_client=client)
    assert models == ["glm-5", "kimi-k2.5"]


def test_fetch_opencode_models_raises_on_http_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="Unauthorized")

    settings = Settings(opencode_api_key="bad-key")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(LLMConfigurationError, match="HTTP 401"):
            fetch_opencode_models(settings, http_client=client)
