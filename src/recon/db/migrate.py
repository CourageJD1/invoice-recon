"""Applies the SQL files in migrations/ in name order, each once, each in its own transaction."""

from __future__ import annotations

from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"


def migrate(conn) -> list[str]:
    """Apply any migrations not yet applied. Returns the names applied this time."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            name        text PRIMARY KEY,
            applied_at  timestamptz NOT NULL DEFAULT now()
        )
    """)
    applied = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
    done = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        if path.name in applied:
            continue
        with conn.transaction():
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
        done.append(path.name)
    conn.commit()
    return done
