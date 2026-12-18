"""Shared fixtures. PostgreSQL ones work in a throwaway schema dropped afterwards, and
skip the test when no DATABASE_URL is set (in the environment or .env), unless
REQUIRE_DATABASE is set, as it is in CI, where a skip would hide a broken setup."""

import os
import uuid

import pytest

from recon.db.connection import connect, database_url

DB_URL = database_url()


@pytest.fixture
def pg_schema():
    """A function that opens a connection to a fresh, empty schema."""
    if DB_URL is None:
        if os.environ.get("REQUIRE_DATABASE"):
            pytest.fail("REQUIRE_DATABASE is set but DATABASE_URL isn't")
        pytest.skip("DATABASE_URL isn't set, so the PostgreSQL tests are skipped")
    import psycopg

    schema = f"test_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(DB_URL, autocommit=True) as admin:
        admin.execute(f'CREATE SCHEMA "{schema}"')
    try:
        yield lambda: connect(DB_URL, schema=schema)
    finally:
        with psycopg.connect(DB_URL, autocommit=True) as admin:
            admin.execute(f'DROP SCHEMA "{schema}" CASCADE')


@pytest.fixture
def conn(pg_schema):
    with pg_schema() as connection:
        yield connection
