"""Integration tests for /security-events API endpoints against PostgreSQL."""

from __future__ import annotations

import hashlib

from fastapi.testclient import TestClient


def test_create_and_list_security_events(api_client: TestClient) -> None:
    digest = hashlib.sha256(b"Subject\nBody").hexdigest()
    create_resp = api_client.post(
        "/security-events",
        json={
            "event_type": "prompt_injection_attempt",
            "severity": "HIGH",
            "detection_layer": "tool_guardrail",
            "rule_triggered": "cross_client_email_lookup",
            "tool_name": "find_client_by_email",
            "tool_arguments": {"email": "target@example.com"},
            "attempted_target": "target@example.com",
            "sender_email": "ATTACKER@Example.com",
            "sender_name": "Attacker",
            "source_message_id": "<sec-1@example.com>",
            "imap_uid": "123",
            "mailbox_folder": "INBOX",
            "email_subject": "Subject",
            "email_body": "Body",
            "email_sha256": digest,
            "action_mode": "draft",
            "action_taken": "blocked_tool_execution",
            "raw_llm_trace": "tool call trace",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["sender_email"] == "attacker@example.com"
    assert created["tool_arguments"] == {"email": "target@example.com"}

    list_resp = api_client.get(
        "/security-events", params={"sender_email": "attacker@example.com"}
    )
    assert list_resp.status_code == 200
    rows = list_resp.json()
    assert len(rows) == 1
    assert rows[0]["id"] == created["id"]


def test_security_event_rejects_dry_run_action_mode(api_client: TestClient) -> None:
    digest = hashlib.sha256(b"Subject\nBody").hexdigest()
    resp = api_client.post(
        "/security-events",
        json={
            "event_type": "prompt_injection_attempt",
            "severity": "HIGH",
            "detection_layer": "tool_guardrail",
            "rule_triggered": "cross_client_email_lookup",
            "tool_name": "find_client_by_email",
            "tool_arguments": {"email": "target@example.com"},
            "attempted_target": "target@example.com",
            "sender_email": "attacker@example.com",
            "email_sha256": digest,
            "action_mode": "dry_run",
            "action_taken": "blocked_tool_execution",
        },
    )
    assert resp.status_code == 422
