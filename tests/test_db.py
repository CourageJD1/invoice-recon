"""PostgreSQL tests. Each one works in a throwaway schema that is dropped afterwards.

Skipped when no DATABASE_URL is set (in the environment or .env).
"""

import uuid
from datetime import date

import pytest
from helpers import perfect_extractions

from recon.datagen.scenario import generate_batch
from recon.db.connection import connect, database_url
from recon.db.migrate import migrate
from recon.db.store import match_batch, save_batch, save_documents, save_payments, summary
from recon.grading import grade
from recon.match.evaluate import grading_rows

URL = database_url()
pytestmark = pytest.mark.skipif(URL is None, reason="DATABASE_URL isn't set, so the PostgreSQL tests are skipped")
AS_OF = date(2026, 10, 31)
NO_HASH = "0" * 64


@pytest.fixture
def conn():
    import psycopg

    schema = f"test_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(f'CREATE SCHEMA "{schema}"')
    try:
        with connect(URL, schema=schema) as c:
            yield c
    finally:
        with psycopg.connect(URL, autocommit=True) as admin:
            admin.execute(f'DROP SCHEMA "{schema}" CASCADE')


def load(conn, seed=7):
    batch = generate_batch("T", seed=seed, as_of=AS_OF)
    key = batch.answer_key()
    extractions = perfect_extractions(key)
    batch_id = save_batch(conn, "T", AS_OF)
    doc_ids = save_documents(conn, batch_id, [(e, NO_HASH) for e in extractions])
    pay_ids = save_payments(conn, batch_id, batch.payment_rows())
    return batch, key, extractions, batch_id, doc_ids, pay_ids


def test_migrations_apply_once(conn):
    assert migrate(conn) == ["0001_initial.sql"]
    assert migrate(conn) == []


def test_a_stored_run_catches_every_problem(conn):
    migrate(conn)
    batch, key, extractions, batch_id, doc_ids, pay_ids = load(conn)
    run_id, result = match_batch(conn, batch_id, AS_OF)

    graded = grade(*grading_rows(extractions, batch.payment_rows(), result, doc_ids, pay_ids), key)
    assert graded["problems"]["caught"] == graded["problems"]["total"]
    assert graded["false_alarms"] == []
    assert graded["matching"]["correct"] == graded["matching"]["payments"]

    counts = summary(conn, "T")
    assert sum(counts["documents"].values()) == len(extractions)
    assert sum(counts["payments"].values()) == len(batch.payment_rows())
    assert sum(counts["flags"].values()) == len(result.flags)


def test_loading_again_updates_rows_instead_of_adding_them(conn):
    migrate(conn)
    first = load(conn)
    second = load(conn)
    assert first[4] == second[4] and first[5] == second[5]       # same document and payment IDs
    assert conn.execute("SELECT count(*) FROM documents").fetchone()[0] == len(first[2])


def test_the_views_show_only_the_latest_run(conn):
    migrate(conn)
    *_, batch_id, _, _ = load(conn)
    match_batch(conn, batch_id, AS_OF)
    latest, result = match_batch(conn, batch_id, AS_OF)
    runs = {row[0] for row in conn.execute("SELECT DISTINCT run_id FROM exceptions")}
    assert runs == {latest}
    assert conn.execute("SELECT count(*) FROM exceptions").fetchone()[0] == len(result.flags)
