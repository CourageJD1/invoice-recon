"""Read-side queries for the API and the dashboard. Values come back JSON-ready:
amounts as strings (exact to the cent), dates as YYYY-MM-DD."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from recon import flags as F

FLAG_LABELS = {
    F.AMOUNT_MISMATCH: "Wrong amount",
    F.MISSING_PAYMENT: "Missing payment",
    F.DUPLICATE_INVOICE: "Duplicate invoice",
    F.SUSPECTED_DUPLICATE: "Suspected duplicate",
    F.UNMATCHED_PAYMENT: "Unmatched payment",
    F.DUPLICATE_PAYMENT: "Paid twice",
}


def _plain(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    return value


def rows(conn, sql: str, params: tuple = ()) -> list[dict]:
    cursor = conn.execute(sql, params)
    names = [c.name for c in cursor.description]
    return [{n: _plain(v) for n, v in zip(names, row)} for row in cursor.fetchall()]


def list_batches(conn) -> list[dict]:
    return rows(conn, """
        SELECT b.name, b.as_of, r.run_id, r.finished_at AS last_matched,
               (SELECT count(*) FROM documents d WHERE d.batch_id = b.id) AS documents,
               (SELECT count(*) FROM payments p WHERE p.batch_id = b.id) AS payments,
               (SELECT count(*) FROM exceptions e WHERE e.batch = b.name) AS flags
        FROM batches b
        LEFT JOIN latest_runs r ON r.batch_id = b.id
        ORDER BY b.name
    """)


def _counts(conn, sql: str, params: tuple) -> dict[str, int]:
    return {row[0]: row[1] for row in conn.execute(sql, params)}


def batch_summary(conn, name: str) -> dict | None:
    batch = conn.execute("SELECT id, as_of FROM batches WHERE name = %s", (name,)).fetchone()
    if batch is None:
        return None
    batch_id, as_of = batch
    run = conn.execute("SELECT run_id, as_of, finished_at FROM latest_runs WHERE batch_id = %s",
                       (batch_id,)).fetchone()
    documents = conn.execute("SELECT count(*), count(*) FILTER (WHERE status = 'needs_review') "
                             "FROM documents WHERE batch_id = %s", (batch_id,)).fetchone()
    payments = conn.execute("SELECT count(*) FROM payments WHERE batch_id = %s", (batch_id,)).fetchone()[0]

    problems = {}
    if run is not None:
        # One count per problem type: documents affected, or payments for unmatched payments.
        for flag, docs, pays in conn.execute(
                "SELECT flag, count(*) FILTER (WHERE item_type = 'document'), "
                "count(*) FILTER (WHERE item_type = 'payment') FROM exceptions WHERE batch = %s GROUP BY flag",
                (name,)):
            problems[flag] = pays if flag == F.UNMATCHED_PAYMENT else docs
    return {
        "batch": name,
        "as_of": _plain(as_of),
        "run": None if run is None else {"id": run[0], "as_of": _plain(run[1]), "finished_at": _plain(run[2])},
        "documents": {"total": documents[0], "needs_review": documents[1]},
        "payments": {"total": payments},
        "document_outcomes": _counts(conn, "SELECT outcome, count(*) FROM document_status WHERE batch = %s "
                                           "GROUP BY outcome", (name,)),
        "payment_outcomes": _counts(conn, "SELECT outcome, count(*) FROM payment_status WHERE batch = %s "
                                          "GROUP BY outcome", (name,)),
        "problems": dict(sorted(problems.items(), key=lambda kv: (-kv[1], kv[0]))),
    }


def exceptions(conn, name: str, flag: str | None = None) -> list[dict]:
    sql = ("SELECT flag, reason, item_type, item, counterparty, reference, amount, currency "
           "FROM exceptions WHERE batch = %s")
    params: tuple = (name,)
    if flag:
        sql += " AND flag = %s"
        params += (flag,)
    found = rows(conn, sql + " ORDER BY flag, item_type, item", params)
    for row in found:
        row["label"] = FLAG_LABELS.get(row["flag"], row["flag"])
    return found


def documents(conn, name: str, outcome: str | None = None) -> list[dict]:
    """Documents with their outcome from the latest run, or 'not matched yet' before the first run."""
    if conn.execute("SELECT 1 FROM latest_runs r JOIN batches b ON b.id = r.batch_id WHERE b.name = %s",
                    (name,)).fetchone():
        sql = ("SELECT document_id AS id, file_name, read_status, outcome, doc_type, supplier_name, number, "
               "issue_date, due_date, currency, total, paid, flags FROM document_status WHERE batch = %s")
    else:
        sql = ("SELECT d.id, d.file_name, d.status AS read_status, 'not matched yet' AS outcome, d.doc_type, "
               "d.supplier_name, d.number, d.issue_date, d.due_date, d.currency, d.total, NULL AS paid, "
               "NULL AS flags FROM documents d JOIN batches b ON b.id = d.batch_id WHERE b.name = %s")
    params: tuple = (name,)
    if outcome:
        sql = f"SELECT * FROM ({sql}) s WHERE outcome = %s"
        params += (outcome,)
    return rows(conn, f"SELECT * FROM ({sql}) t ORDER BY file_name", params)


def payments(conn, name: str, outcome: str | None = None) -> list[dict]:
    if conn.execute("SELECT 1 FROM latest_runs r JOIN batches b ON b.id = r.batch_id WHERE b.name = %s",
                    (name,)).fetchone():
        sql = ("SELECT payment_id AS id, payment_ref, payment_date, payee, amount, currency, reference, "
               "documents, rules, flags, outcome FROM payment_status WHERE batch = %s")
    else:
        sql = ("SELECT p.id, p.payment_ref, p.payment_date, p.payee, p.amount, p.currency, p.reference, "
               "NULL AS documents, NULL AS rules, NULL AS flags, 'not matched yet' AS outcome "
               "FROM payments p JOIN batches b ON b.id = p.batch_id WHERE b.name = %s")
    params: tuple = (name,)
    if outcome:
        sql = f"SELECT * FROM ({sql}) s WHERE outcome = %s"
        params += (outcome,)
    return rows(conn, f"SELECT * FROM ({sql}) t ORDER BY payment_ref", params)


def needs_review(conn, name: str) -> list[dict]:
    return rows(conn, """
        SELECT d.id, d.file_name, d.problems
        FROM documents d JOIN batches b ON b.id = d.batch_id
        WHERE b.name = %s AND d.status = 'needs_review'
        ORDER BY d.file_name
    """, (name,))
