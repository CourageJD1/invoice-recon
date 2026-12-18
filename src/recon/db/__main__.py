"""Command line for the database.

    python -m recon.db migrate   # create or update the tables and views
    python -m recon.db check     # test the connection
"""

from __future__ import annotations

import argparse

from .connection import connect
from .migrate import migrate


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m recon.db", description="PostgreSQL schema and connection.")
    parser.add_argument("command", choices=("migrate", "check"))
    args = parser.parse_args(argv)

    with connect() as conn:
        if args.command == "migrate":
            applied = migrate(conn)
            print("Applied: " + ", ".join(applied) if applied else "The schema is up to date.")
            return
        user, db, version = conn.execute(
            "SELECT current_user, current_database(), current_setting('server_version')").fetchone()
        print(f"Connected as {user} to {db} on PostgreSQL {version}")
        exists = conn.execute("SELECT to_regclass('schema_migrations')").fetchone()[0]
        names = [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")] if exists else []
        print("Migrations applied: " + (", ".join(names) if names else "none yet (run: python -m recon.db migrate)"))


if __name__ == "__main__":
    main()
