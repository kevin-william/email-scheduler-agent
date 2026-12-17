"""Pytest fixtures backed by real PostgreSQL container for CRUD and GiST tests."""

from __future__ import annotations

import os
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from email_monitor.api.app import create_app
from email_monitor.config import Settings
from email_monitor.db import create_db_engine, init_db


def _test_database_url() -> str:
    return os.getenv(
        "TEST_DATABASE_URL",
        os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg://scheduler:scheduler_dev_pass@127.0.0.1:5432/email_monitor",
        ),
    )


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    return Settings(
        database_url=_test_database_url(),
        timezone="America/Sao_Paulo",
        business_hours_start="09:00",
        business_hours_end="18:00",
        appointment_duration_minutes=30,
        work_days="0,1,2,3,4",
    )


@pytest.fixture(scope="session")
def db_engine(test_settings: Settings):
    engine = create_db_engine(test_settings.database_url)
    init_db(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def clean_tables(db_engine) -> None:
    with db_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE security_events, client_appointments, processed_emails, "
                "appointments, clients RESTART IDENTITY CASCADE"
            )
        )


@pytest.fixture()
def api_client(test_settings: Settings, db_engine, clean_tables) -> Iterator[TestClient]:
    app = create_app(test_settings, auto_init_db=False)
    with TestClient(app) as client:
        yield client
