"""Unit tests for strict credential and live dependency preflight checks (Google GenAI default)."""

from __future__ import annotations

from unittest.mock import MagicMock

import httpx
import pytest
from gmail_client.exceptions import GmailAuthError
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from email_monitor import preflight
from email_monitor.config import Settings
from email_monitor.preflight import PreflightError, run_preflight, verify_llm_access


class _FakePingModel(GenericFakeChatModel):
    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return RunnableLambda(lambda msgs: self.invoke(msgs))


def _valid_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "llm_provider": "google",
        "google_api_key": "google-test-key",
        "google_base_url": "https://generativelanguage.googleapis.com",
        "google_model": "gemini-2.5-flash",
        "gmail_address": "clinica@gmail.com",
        "gmail_app_password": "real-app-password",
        "action_mode": "draft",
        "api_base_url": "http://api.test",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_run_preflight_succeeds_when_all_accesses_pass(monkeypatch) -> None:
    settings = _valid_settings()
    monkeypatch.setattr(preflight, "verify_database_access", lambda _s: None)

    api_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"status": "ok", "database": "postgresql"})
    )

    def llm_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "google-test-key"
        assert "key=" not in str(request.url)
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    }
                ]
            },
        )

    llm_transport = httpx.MockTransport(llm_handler)
    fake_llm = _FakePingModel(
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[{"id": "1", "name": "ping", "args": {"message": "ok"}}],
                )
            ]
        )
    )
    fake_gmail = MagicMock()

    with (
        httpx.Client(base_url="http://api.test", transport=api_transport) as api_http,
        httpx.Client(transport=llm_transport) as llm_http,
    ):
        report = run_preflight(
            settings,
            api_client=api_http,
            gmail_client=fake_gmail,
            llm_http_client=llm_http,
            llm_factory=lambda _s: fake_llm,
        )

    assert report.database_ok is True
    assert report.api_ok is True
    assert report.llm_ok is True
    assert report.llm_provider == "google"
    assert report.llm_model == "gemini-2.5-flash"
    assert report.catalog_count == 1
    assert report.gmail_ok is True
    fake_gmail.verify_access.assert_called_once()


def test_verify_llm_access_rejects_model_absent_or_without_generate_content() -> None:
    settings = _valid_settings(google_model="text-embedding-004")

    def llm_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/text-embedding-004",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(llm_handler)) as llm_http:
        with pytest.raises(PreflightError, match="GOOGLE_MODEL='text-embedding-004'") as exc_info:
            verify_llm_access(settings, http_client=llm_http)
    assert "generateContent" in str(exc_info.value)


def test_verify_llm_access_redacts_google_api_key_on_catalog_and_invoke_errors() -> None:
    secret = "AIzaSySecretKeyNeverExpose"
    settings = _valid_settings(google_api_key=secret)

    # Error 1: catalog failure containing secret
    bad_transport = httpx.MockTransport(
        lambda _req: httpx.Response(403, text=f"Invalid key {secret}")
    )
    with httpx.Client(transport=bad_transport) as llm_http:
        with pytest.raises(PreflightError) as exc_info:
            verify_llm_access(settings, http_client=llm_http)
    assert secret not in str(exc_info.value)

    # Error 2: invocation exception containing secret
    ok_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    }
                ]
            },
        )
    )

    class _ExplodingLlm(_FakePingModel):
        def bind_tools(self, tools, *, tool_choice=None, **kwargs):
            def _boom(_msgs):
                raise RuntimeError(f"Upstream rejected {secret}")

            return RunnableLambda(_boom)

    with httpx.Client(transport=ok_transport) as llm_http:
        with pytest.raises(PreflightError) as exc_info2:
            verify_llm_access(
                settings,
                http_client=llm_http,
                llm_factory=lambda _s: _ExplodingLlm(messages=iter([])),
            )
    assert secret not in str(exc_info2.value)


def test_run_preflight_fails_when_api_health_is_unreachable(monkeypatch) -> None:
    settings = _valid_settings()
    monkeypatch.setattr(preflight, "verify_database_access", lambda _s: None)

    api_transport = httpx.MockTransport(lambda _req: httpx.Response(503, text="down"))
    with httpx.Client(base_url="http://api.test", transport=api_transport) as api_http:
        with pytest.raises(PreflightError, match="HTTP 503"):
            run_preflight(settings, api_client=api_http)


def test_run_preflight_fails_when_gmail_access_fails(monkeypatch) -> None:
    settings = _valid_settings()
    monkeypatch.setattr(preflight, "verify_database_access", lambda _s: None)

    api_transport = httpx.MockTransport(lambda _req: httpx.Response(200, json={"status": "ok"}))
    llm_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    }
                ]
            },
        )
    )
    fake_llm = _FakePingModel(
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[{"id": "1", "name": "ping", "args": {"message": "ok"}}],
                )
            ]
        )
    )
    fake_gmail = MagicMock()
    fake_gmail.verify_access.side_effect = GmailAuthError("IMAP login failed")

    with (
        httpx.Client(base_url="http://api.test", transport=api_transport) as api_http,
        httpx.Client(transport=llm_transport) as llm_http,
    ):
        with pytest.raises(PreflightError, match="IMAP login failed"):
            run_preflight(
                settings,
                api_client=api_http,
                gmail_client=fake_gmail,
                llm_http_client=llm_http,
                llm_factory=lambda _s: fake_llm,
            )
