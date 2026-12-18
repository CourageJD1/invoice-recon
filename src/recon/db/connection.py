"""Connecting to PostgreSQL with the DATABASE_URL from the environment or .env."""

from __future__ import annotations

import os
from pathlib import Path


def setting(name: str, env_file: Path = Path(".env")) -> str | None:
    """A setting from the environment, else from a .env file in the current folder."""
    if os.environ.get(name):
        return os.environ[name]
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


def database_url(env_file: Path = Path(".env")) -> str | None:
    """DATABASE_URL from the environment, else from a .env file in the current folder."""
    return setting("DATABASE_URL", env_file)


def connect(url: str | None = None, *, schema: str | None = None):
    """A psycopg connection. ``schema`` sets the search path (the tests use a throwaway schema)."""
    import psycopg

    url = url or database_url()
    if not url:
        raise RuntimeError("DATABASE_URL isn't set. Put it in .env or the environment (see README).")
    if schema:
        return psycopg.connect(url, options=f"-c search_path={schema}")
    return psycopg.connect(url)
