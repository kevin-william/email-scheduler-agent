"""Unit tests for TASK-LLM-04 CLI commands (check-llm, simulate, run-once, watch)."""

from __future__ import annotations

import os
import signal

import httpx
from gmail_client.models import EmailMessageData
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from email_monitor import cli
from email_monitor.agent.llm import LLMConfigurationError
from email_monitor.config import Settings


class _FakeCliModel(GenericFakeChatModel):
    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return RunnableLambda(lambda msgs: self.invoke(msgs))


def test_cli_check_llm_succeeds_when_catalog_and_ping_tool_call_are_valid(
    monkeypatch,
    capsys,
) -> None:
    settings = Settings(_env_file=None, opencode_api_key="oc-test-key", opencode_model="glm-5.3")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "fetch_opencode_models", lambda _s: ["glm-5.3", "kimi-k2.5"])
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
    assert "glm-5.3" in out
    assert "sim" in out


def test_cli_check_llm_fails_when_model_does_not_return_ping_tool_call(
    monkeypatch,
    capsys,
) -> None:
    settings = Settings(_env_file=None, opencode_api_key="oc-secret-key", opencode_model="glm-5.3")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "fetch_opencode_models", lambda _s: ["glm-5.3"])
    # Model replies with plain text instead of calling ping
    llm = _FakeCliModel(messages=iter([AIMessage(content="ok")]))
    monkeypatch.setattr(cli, "build_chat_model", lambda _s: llm)

    exit_code = cli.main(["check-llm"])
    err = capsys.readouterr().err
    assert exit_code == 1
    assert "ping" in err
    assert "oc-secret-key" not in err


def test_cli_check_llm_fails_on_catalog_error_without_exposing_key(
    monkeypatch,
    capsys,
) -> None:
    settings = Settings(_env_file=None, opencode_api_key="oc-secret-key", opencode_model="glm-5.3")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    def _fail_catalog(_s):
        raise LLMConfigurationError("Failed to list OpenCode models (HTTP 401): Unauthorized")

    monkeypatch.setattr(cli, "fetch_opencode_models", _fail_catalog)

    exit_code = cli.main(["check-llm"])
    err = capsys.readouterr().err
    assert exit_code == 1
    assert "HTTP 401" in err
    assert "oc-secret-key" not in err


def test_cli_simulate_forces_dry_run_without_gmail_client_and_closes_http(
    monkeypatch,
    capsys,
) -> None:
    # Even if Settings is configured with auto_send, simulate must force dry_run
    settings = Settings(
        _env_file=None,
        opencode_api_key="oc-test-key",
        action_mode="auto_send",
        api_base_url="http://api.test",
    )
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    def _fail_gmail(*_args, **_kwargs):
        raise AssertionError("GmailClient must NOT be instantiated by simulate")

    monkeypatch.setattr(cli, "GmailClient", _fail_gmail)

    llm = _FakeCliModel(
        messages=iter(
            [
                AIMessage(content='{"intent": "inquiry", "suspicious_prompt_injection": false}'),
                AIMessage(content="Temos horarios livres na segunda as 10:00 e 14:00."),
            ]
        )
    )
    monkeypatch.setattr(cli, "build_chat_model", lambda _s: llm)

    created_clients: list[httpx.Client] = []
    real_client_cls = httpx.Client

    def _fake_httpx_client(**kwargs):
        client = real_client_cls(
            base_url=kwargs.get("base_url", "http://api.test"),
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=[])),
        )
        created_clients.append(client)
        return client

    monkeypatch.setattr(cli.httpx, "Client", _fake_httpx_client)

    exit_code = cli.main(
        [
            "simulate",
            "--from",
            "cliente@example.test",
            "--subject",
            "Consulta",
            "--body",
            "Quero saber os horarios de segunda",
        ]
    )
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "reply_only" in out
    assert "10:00" in out
    assert len(created_clients) == 1
    assert created_clients[0].is_closed is True


def test_cli_run_once_respects_limit_and_closes_http_client(monkeypatch, capsys) -> None:
    settings = Settings(
        _env_file=None,
        opencode_api_key="oc-test-key",
        action_mode="dry_run",
        max_emails_per_poll=10,
    )
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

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

    monkeypatch.setattr(cli, "GmailClient", _FakeGmail)
    llm = _FakeCliModel(messages=iter([]))
    monkeypatch.setattr(cli, "build_chat_model", lambda _s: llm)

    real_client_cls = httpx.Client

    def _fake_httpx_client(**kwargs):
        client = real_client_cls(
            base_url=kwargs.get("base_url", "http://api.test"),
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=[])),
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
    settings = Settings(
        _env_file=None,
        opencode_api_key="oc-test-key",
        action_mode="dry_run",
        poll_interval_seconds=5,
        max_emails_per_poll=4,
    )
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    batch_calls: list[int] = []
    created_clients: list[httpx.Client] = []

    class _FakeGmail:
        def __init__(self, _cfg) -> None:
            pass

        def fetch_unread_emails(self, *, mailbox=None, limit=10):
            batch_calls.append(limit)
            # Trigger SIGTERM during the first batch; watch must finish it and exit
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

    monkeypatch.setattr(cli, "GmailClient", _FakeGmail)
    llm = _FakeCliModel(messages=iter([]))
    monkeypatch.setattr(cli, "build_chat_model", lambda _s: llm)

    real_client_cls = httpx.Client

    def _fake_httpx_client(**kwargs):
        client = real_client_cls(
            base_url=kwargs.get("base_url", "http://api.test"),
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=[])),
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
    settings = Settings(_env_file=None, opencode_api_key="oc-test-key")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    assert cli.main(["run-once", "--limit", "0"]) == 2
    assert cli.main(["watch", "--interval", "-1"]) == 2
