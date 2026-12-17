"""FastAPI application factory for clients and appointments CRUD."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from email_monitor.api.routes.appointments import router as appointments_router
from email_monitor.api.routes.clients import router as clients_router
from email_monitor.api.routes.processed_emails import router as processed_emails_router
from email_monitor.api.routes.security import router as security_router
from email_monitor.config import Settings, get_settings
from email_monitor.db import create_db_engine, create_session_factory, init_db
from email_monitor.services.exceptions import (
    ConflictError,
    DomainValidationError,
    NotFoundError,
)


def create_app(
    settings: Settings | None = None,
    *,
    auto_init_db: bool = True,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    app_settings = settings or get_settings()
    engine = create_db_engine(app_settings.database_url)
    session_factory = create_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if auto_init_db:
            init_db(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="Email Monitor — Consultas & Clientes API",
        version="0.1.0",
        description="API CRUD para gerenciamento de clientes, consultas e associacoes.",
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.engine = engine
    app.state.session_factory = session_factory

    @app.exception_handler(NotFoundError)
    async def _handle_not_found(_request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})

    @app.exception_handler(ConflictError)
    async def _handle_conflict(_request: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})

    @app.exception_handler(DomainValidationError)
    async def _handle_validation(_request: Request, exc: DomainValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": str(exc)},
        )

    @app.get("/health", tags=["health"])
    def healthcheck() -> dict[str, str]:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "database": "postgresql"}

    app.include_router(clients_router)
    app.include_router(appointments_router)
    app.include_router(security_router)
    app.include_router(processed_emails_router)
    return app


app = create_app()
