"""Unit tests for strict credential and live dependency preflight checks."""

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
from email_monitor.preflight import PreflightError, run_preflight


class _FakePingModel(GenericFakeChatModel):
    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return RunnableLambda(lambda msgs: self.invoke(msgs))


def _valid_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "opencode_api_key": "oc-test-key",
        "opencode_model": "glm-5.3",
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
    llm_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"data": [{"id": "glm-5.3"}]})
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
    assert report.llm_model == "glm-5.3"
    assert report.gmail_ok is True
    fake_gmail.verify_access.assert_called_once()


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
        lambda _req: httpx.Response(200, json={"data": [{"id": "glm-5.3"}]})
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
