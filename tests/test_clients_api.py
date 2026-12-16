"""Integration tests for /clients CRUD endpoints against PostgreSQL."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_healthcheck(api_client: TestClient) -> None:
    resp = api_client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "postgresql"}


def test_client_full_crud_lifecycle(api_client: TestClient) -> None:
    # Create
    create_resp = api_client.post(
        "/clients",
        json={
            "name": "Ana Costa",
            "email": "ANA@Example.com",
            "phone": "11999990000",
            "notes": "Prefere manha",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["email"] == "ana@example.com"
    client_id = created["id"]

    # Duplicate email conflict
    dup_resp = api_client.post(
        "/clients",
        json={"name": "Ana 2", "email": "ana@example.com"},
    )
    assert dup_resp.status_code == 409

    # List & search (partial q + exact email filter)
    list_resp = api_client.get("/clients", params={"q": "ana"})
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    exact_resp = api_client.get("/clients", params={"email": "  ANA@Example.com "})
    assert exact_resp.status_code == 200
    assert len(exact_resp.json()) == 1
    assert exact_resp.json()[0]["id"] == client_id

    not_found_exact = api_client.get("/clients", params={"email": "other@example.com"})
    assert not_found_exact.status_code == 200
    assert not_found_exact.json() == []

    # Get detail
    detail_resp = api_client.get(f"/clients/{client_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["appointments"] == []

    # Patch update
    patch_resp = api_client.patch(
        f"/clients/{client_id}",
        json={"name": "Ana Costa Silva", "phone": "11988887777"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["name"] == "Ana Costa Silva"
    assert patch_resp.json()["phone"] == "11988887777"

    # Delete
    del_resp = api_client.delete(f"/clients/{client_id}")
    assert del_resp.status_code == 204

    # Not found after delete
    missing_resp = api_client.get(f"/clients/{client_id}")
    assert missing_resp.status_code == 404
