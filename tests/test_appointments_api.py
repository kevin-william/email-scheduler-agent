"""Integration tests for /appointments CRUD, availability, GiST overlaps, and associations."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _create_sample_client(api_client: TestClient, name: str, email: str) -> int:
    resp = api_client.post("/clients", json={"name": name, "email": email})
    assert resp.status_code == 201
    return int(resp.json()["id"])


def test_appointment_crud_soft_delete_and_gist_conflict(api_client: TestClient) -> None:
    c1 = _create_sample_client(api_client, "Carlos Lima", "carlos@example.com")
    c2 = _create_sample_client(api_client, "Beatriz Souza", "beatriz@example.com")

    # Strict client validation: non-existent client_id fails with 404
    bad_client = api_client.post(
        "/appointments",
        json={
            "title": "Consulta Ortopedia",
            "start_time": "2026-12-21T10:00:00-03:00",
            "client_ids": [9999],
        },
    )
    assert bad_client.status_code == 404

    # Outside business hours (20:00) fails with 422
    outside_hours = api_client.post(
        "/appointments",
        json={
            "title": "Consulta Noturna",
            "start_time": "2026-12-21T20:00:00-03:00",
            "client_ids": [c1],
        },
    )
    assert outside_hours.status_code == 422

    # Create valid 30-min appointment (10:00 - 10:30 local)
    create_resp = api_client.post(
        "/appointments",
        json={
            "title": "Consulta Inicial",
            "reason": "Avaliacao clinica",
            "start_time": "2026-12-21T10:00:00-03:00",
            "client_ids": [c1],
        },
    )
    assert create_resp.status_code == 201
    appt = create_resp.json()
    appt_id = appt["id"]
    assert appt["status"] == "scheduled"
    assert len(appt["clients"]) == 1
    assert appt["clients"][0]["client_id"] == c1
    assert appt["clients"][0]["role"] == "primary"

    # Overlapping slot (10:15 - 10:45) blocked by PostgreSQL GiST ExcludeConstraint -> 409
    overlap_resp = api_client.post(
        "/appointments",
        json={
            "title": "Conflito",
            "start_time": "2026-12-21T10:15:00-03:00",
            "client_ids": [c2],
        },
    )
    assert overlap_resp.status_code == 409

    # Back-to-back slot [10:30, 11:00) succeeds because range is half-open [)
    adjacent_resp = api_client.post(
        "/appointments",
        json={
            "title": "Consulta Adjacente",
            "start_time": "2026-12-21T10:30:00-03:00",
            "client_ids": [c2],
        },
    )
    assert adjacent_resp.status_code == 201

    # Availability reflects 2 booked slots on 2026-12-21 (Monday)
    avail_resp = api_client.get("/appointments/availability", params={"date": "2026-12-21"})
    assert avail_resp.status_code == 200
    avail = avail_resp.json()
    assert len(avail["booked_slots"]) == 2
    assert len(avail["available_slots"]) == 16  # 09:00-18:00 = 18 slots of 30m, 2 booked

    # Soft-delete via DELETE /appointments/{id} sets status='cancelled' and frees slot
    del_resp = api_client.delete(f"/appointments/{appt_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["status"] == "cancelled"

    # Re-booking the cancelled slot 10:00 - 10:30 succeeds (partial ExcludeConstraint WHERE status <> 'cancelled')
    rebook_resp = api_client.post(
        "/appointments",
        json={
            "title": "Novo Agendamento 10h",
            "start_time": "2026-12-21T10:00:00-03:00",
            "client_ids": [c2],
        },
    )
    assert rebook_resp.status_code == 201


def test_client_appointment_association_crud(api_client: TestClient) -> None:
    c1 = _create_sample_client(api_client, "Joao", "joao@example.com")
    c2 = _create_sample_client(api_client, "Maria", "maria@example.com")

    appt_resp = api_client.post(
        "/appointments",
        json={
            "title": "Consulta Familiar",
            "start_time": "2026-12-22T14:00:00-03:00",
            "client_ids": [c1],
        },
    )
    assert appt_resp.status_code == 201
    appt_id = appt_resp.json()["id"]

    # Link second client
    link_resp = api_client.post(
        f"/appointments/{appt_id}/clients",
        json={"client_id": c2, "role": "companion"},
    )
    assert link_resp.status_code == 201
    assert link_resp.json()["role"] == "companion"

    # Duplicate link -> 409
    dup_link = api_client.post(
        f"/appointments/{appt_id}/clients",
        json={"client_id": c2, "role": "participant"},
    )
    assert dup_link.status_code == 409

    # Update role
    patch_link = api_client.patch(
        f"/appointments/{appt_id}/clients/{c2}",
        json={"role": "participant"},
    )
    assert patch_link.status_code == 200
    assert patch_link.json()["role"] == "participant"

    # List from client side
    client_appts = api_client.get(f"/clients/{c2}/appointments")
    assert client_appts.status_code == 200
    assert len(client_appts.json()) == 1

    # Unlink
    unlink_resp = api_client.delete(f"/appointments/{appt_id}/clients/{c2}")
    assert unlink_resp.status_code == 204

    links_after = api_client.get(f"/appointments/{appt_id}/clients")
    assert links_after.status_code == 200
    assert [row["client_id"] for row in links_after.json()] == [c1]
