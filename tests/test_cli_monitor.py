"""Unit tests for strict preflight and CLI commands (Google GenAI default)."""

from __future__ import annotations

import os
import signal

import httpx
import pytest
from gmail_client.models import EmailMessageData
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from email_monitor import cli, preflight
from email_monitor.agent.llm import LLMConfigurationError
from email_monitor.config import Settings
from email_monitor.preflight import PreflightError, PreflightReport


class _FakeCliModel(GenericFakeChatModel):
    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return RunnableLambda(lambda msgs: self.invoke(msgs))


def _configured_settings(**overrides) -> Settings:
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


def test_cli_does_not_expose_simulate_command() -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["simulate", "--from", "a@b.com", "--subject", "Oi", "--body", "Teste"])
    assert exc_info.value.code == 2


def test_cli_check_llm_succeeds_when_catalog_and_ping_tool_call_are_valid(
    monkeypatch,
    capsys,
) -> None:
    settings = _configured_settings()
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(
        preflight,
        "fetch_llm_models",
        lambda _s, **_kw: ["gemini-2.5-flash", "gemini-4-hydrogen"],
    )
    llm = _FakeCliModel(
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[{"id": "call-ping", "name": "ping", "args": {"message": "ok"}}],
                )
            ]
        )
    )
    monkeypatch.setattr(cli, "build_chat_model", lambda _s: llm)

    exit_code = cli.main(["check-llm"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Google GenAI" in out
    assert "gemini-2.5-flash" in out
    assert "sim" in out


def test_cli_check_llm_fails_when_configured_model_is_missing_from_catalog(
    monkeypatch,
    capsys,
) -> None:
    settings = _configured_settings(google_model="gemini-missing")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(preflight, "fetch_llm_models", lambda _s, **_kw: ["gemini-2.5-flash"])

    exit_code = cli.main(["check-llm"])
    err = capsys.readouterr().err
    assert exit_code == 1
    assert "gemini-missing" in err


def test_cli_check_llm_fails_when_model_does_not_return_ping_tool_call(
    monkeypatch,
    capsys,
) -> None:
    settings = _configured_settings(google_api_key="google-secret-key")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(preflight, "fetch_llm_models", lambda _s, **_kw: ["gemini-2.5-flash"])
    llm = _FakeCliModel(messages=iter([AIMessage(content="ok")]))
    monkeypatch.setattr(cli, "build_chat_model", lambda _s: llm)

    exit_code = cli.main(["check-llm"])
    err = capsys.readouterr().err
    assert exit_code == 1
    assert "ping" in err
    assert "google-secret-key" not in err


def test_cli_check_llm_fails_on_catalog_error_without_exposing_key(
    monkeypatch,
    capsys,
) -> None:
    settings = _configured_settings(google_api_key="google-secret-key")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    def _fail_catalog(_s, **_kw):
        raise LLMConfigurationError(
            "Failed to list Google models (HTTP 403): Forbidden for google-secret-key"
        )

    monkeypatch.setattr(preflight, "fetch_llm_models", _fail_catalog)

    exit_code = cli.main(["check-llm"])
    err = capsys.readouterr().err
    assert exit_code == 1
    assert "HTTP 403" in err
    assert "google-secret-key" not in err


def test_cli_preflight_fails_when_credentials_are_missing_or_placeholders(
    monkeypatch,
    capsys,
) -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="google",
        google_api_key="",
        gmail_address="seu.email@gmail.com",
        gmail_app_password="xxxx-xxxx-xxxx-xxxx",
    )
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    exit_code = cli.main(["preflight"])
    err = capsys.readouterr().err
    assert exit_code == 1
    assert "GOOGLE_API_KEY" in err


def test_cli_preflight_succeeds_when_all_dependencies_pass(
    monkeypatch,
    capsys,
) -> None:
    settings = _configured_settings()
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(
        cli,
        "run_preflight",
        lambda _s, **_kw: PreflightReport(
            database_ok=True,
            api_ok=True,
            llm_ok=True,
            llm_provider="google",
            llm_model="gemini-2.5-flash",
            catalog_count=5,
            gmail_ok=True,
        ),
    )

    exit_code = cli.main(["preflight"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Preflight aprovado" in out
    assert "Google GenAI" in out
    assert "gemini-2.5-flash" in out


def test_cli_run_once_aborts_when_preflight_fails(monkeypatch, capsys) -> None:
    settings = _configured_settings()
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    class _FailGmail:
        def __init__(self, _cfg) -> None:
            pass

        def verify_access(self) -> None:
            raise AssertionError("Should not bypass preflight")

        def fetch_unread_emails(self, **_kwargs):
            raise AssertionError("fetch_unread_emails must NOT run when preflight fails")

    monkeypatch.setattr(cli, "GmailClient", _FailGmail)
    monkeypatch.setattr(
        cli,
        "run_preflight",
        lambda _s, **_kw: (_ for _ in ()).throw(PreflightError("Gmail auth failed")),
    )

    created_clients: list[httpx.Client] = []
    real_client_cls = httpx.Client

    def _fake_httpx_client(**kwargs):
        client = real_client_cls(
            base_url=kwargs.get("base_url", "http://api.test"),
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"status": "ok"})),
        )
        created_clients.append(client)
        return client

    monkeypatch.setattr(cli.httpx, "Client", _fake_httpx_client)

    exit_code = cli.main(["run-once", "--limit", "3"])
    err = capsys.readouterr().err
    assert exit_code == 1
    assert "Gmail auth failed" in err
    assert len(created_clients) == 1
    assert created_clients[0].is_closed is True


def test_cli_run_once_respects_limit_and_closes_http_client(monkeypatch, capsys) -> None:
    settings = _configured_settings(max_emails_per_poll=10)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(
        cli,
        "run_preflight",
        lambda _s, **_kw: PreflightReport(
            database_ok=True,
            api_ok=True,
            llm_ok=True,
            llm_provider="google",
            llm_model="gemini-2.5-flash",
            catalog_count=1,
            gmail_ok=True,
        ),
    )

    seen_limits: list[int] = []
    created_clients: list[httpx.Client] = []

    class _FakeGmail:
        def __init__(self, _cfg) -> None:
            pass

        def fetch_unread_emails(self, *, mailbox=None, limit=10):
            seen_limits.append(limit)
            return [
                EmailMessageData(
                    uid="7",
                    mailbox="INBOX",
                    message_id="<ro-1@example.com>",
                    sender_email="c@example.com",
                    subject="Newsletter",
                    body_text="Promocao",
                    is_automated=True,
                )
            ]

        def ensure_folder(self, _folder: str) -> bool:
            return False

        def mark_as_seen(self, _uid: str, mailbox=None) -> None:
            return None

        def move_email(self, _uid: str, _dest: str, *, mailbox=None) -> None:
            return None

    monkeypatch.setattr(cli, "GmailClient", _FakeGmail)
    llm = _FakeCliModel(messages=iter([]))
    monkeypatch.setattr(cli, "build_chat_model", lambda _s: llm)

    real_client_cls = httpx.Client

    def _fake_httpx_client(**kwargs):
        def _handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path == "/processed-emails/claim":
                return httpx.Response(201, json={"id": 1})
            if request.method == "PATCH" and request.url.path == "/processed-emails/1":
                return httpx.Response(200, json={"id": 1})
            return httpx.Response(200, json=[])

        client = real_client_cls(
            base_url=kwargs.get("base_url", "http://api.test"),
            transport=httpx.MockTransport(_handler),
        )
        created_clients.append(client)
        return client

    monkeypatch.setattr(cli.httpx, "Client", _fake_httpx_client)

    exit_code = cli.main(["run-once", "--limit", "3"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert seen_limits == [3]
    assert "1 e-mail(s) processado(s)" in out
    assert len(created_clients) == 1
    assert created_clients[0].is_closed is True


def test_cli_watch_stops_gracefully_on_signal_after_current_batch_and_closes_http(
    monkeypatch,
    capsys,
) -> None:
    settings = _configured_settings(poll_interval_seconds=5, max_emails_per_poll=4)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(
        cli,
        "run_preflight",
        lambda _s, **_kw: PreflightReport(
            database_ok=True,
            api_ok=True,
            llm_ok=True,
            llm_provider="google",
            llm_model="gemini-2.5-flash",
            catalog_count=1,
            gmail_ok=True,
        ),
    )

    batch_calls: list[int] = []
    created_clients: list[httpx.Client] = []

    class _FakeGmail:
        def __init__(self, _cfg) -> None:
            pass

        def fetch_unread_emails(self, *, mailbox=None, limit=10):
            batch_calls.append(limit)
            os.kill(os.getpid(), signal.SIGTERM)
            return [
                EmailMessageData(
                    uid="8",
                    mailbox="INBOX",
                    message_id="<w-1@example.com>",
                    sender_email="c@example.com",
                    subject="Auto",
                    body_text="Auto",
                    is_automated=True,
                )
            ]

        def ensure_folder(self, _folder: str) -> bool:
            return False

        def mark_as_seen(self, _uid: str, mailbox=None) -> None:
            return None

        def move_email(self, _uid: str, _dest: str, *, mailbox=None) -> None:
            return None

    monkeypatch.setattr(cli, "GmailClient", _FakeGmail)
    llm = _FakeCliModel(messages=iter([]))
    monkeypatch.setattr(cli, "build_chat_model", lambda _s: llm)

    real_client_cls = httpx.Client

    def _fake_httpx_client(**kwargs):
        def _handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path == "/processed-emails/claim":
                return httpx.Response(201, json={"id": 2})
            if request.method == "PATCH" and request.url.path == "/processed-emails/2":
                return httpx.Response(200, json={"id": 2})
            return httpx.Response(200, json=[])

        client = real_client_cls(
            base_url=kwargs.get("base_url", "http://api.test"),
            transport=httpx.MockTransport(_handler),
        )
        created_clients.append(client)
        return client

    monkeypatch.setattr(cli.httpx, "Client", _fake_httpx_client)

    exit_code = cli.main(["watch", "--interval", "2"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert batch_calls == [4]
    assert "Ciclo watch: 1 e-mail(s) processado(s)." in out
    assert "Watch encerrado com segurança." in out
    assert len(created_clients) == 1
    assert created_clients[0].is_closed is True


def test_cli_validates_positive_limit_and_interval(monkeypatch) -> None:
    settings = _configured_settings()
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    assert cli.main(["run-once", "--limit", "0"]) == 2
    assert cli.main(["watch", "--interval", "-1"]) == 2
