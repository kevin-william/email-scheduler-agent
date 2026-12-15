"""CLI entrypoint for initializing the database and running the FastAPI server."""

from __future__ import annotations

import argparse

import uvicorn

from email_monitor.config import get_settings
from email_monitor.db import create_db_engine, init_db


def main() -> None:
    parser = argparse.ArgumentParser(description="Appointments API & DB utility")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("db-init", help="Create btree_gist extension and database tables")

    serve_parser = subparsers.add_parser("serve", help="Run the FastAPI server with Uvicorn")
    serve_parser.add_argument("--host", default=None)
    serve_parser.add_argument("--port", type=int, default=None)
    serve_parser.add_argument("--reload", action="store_true")

    args = parser.parse_args()
    settings = get_settings()

    if args.command == "db-init":
        engine = create_db_engine(settings.database_url)
        init_db(engine)
        engine.dispose()
        print("Database initialized successfully.")
    elif args.command == "serve":
        uvicorn.run(
            "email_monitor.api.app:app",
            host=args.host or settings.api_host,
            port=args.port or settings.api_port,
            reload=args.reload,
        )


if __name__ == "__main__":
    main()
