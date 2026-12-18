"""Reading and writing batches, documents, payments and matching runs."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from recon.extract.model import Extraction
from recon.match.engine import Document, Payment, Reconciliation, reconcile

DOCUMENT_FIELDS = (
    "file_sha256", "reader", "status", "problems", "doc_type", "supplier_name", "supplier_tax_id",
    "number", "issue_date", "due_date", "currency", "po_number", "related_invoice_number",
    "subtotal", "tax", "total",
)
PAYMENT_FIELDS = ("payment_date", "payee", "amount", "currency", "reference", "method")


def _upsert(table: str, key: tuple[str, ...], columns: tuple[str, ...]) -> str:
    names = (*key, *columns)
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns)
    return (f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join(['%s'] * len(names))}) "
            f"ON CONFLICT ({', '.join(key)}) DO UPDATE SET {updates} RETURNING id")


def save_batch(conn, name: str, as_of: date) -> int:
    return conn.execute(
        "INSERT INTO batches (name, as_of) VALUES (%s, %s) "
        "ON CONFLICT (name) DO UPDATE SET as_of = EXCLUDED.as_of RETURNING id",
        (name, as_of),
    ).fetchone()[0]


def find_batch(conn, name: str) -> tuple[int, date] | None:
    return conn.execute("SELECT id, as_of FROM batches WHERE name = %s", (name,)).fetchone()


def save_documents(conn, batch_id: int, read: list[tuple[Extraction, str]]) -> dict[str, int]:
    """Insert or update one row per file. ``read`` pairs each extraction with its file's SHA-256."""
    sql = _upsert("documents", ("batch_id", "file_name"), DOCUMENT_FIELDS)
    ids = {}
    for e, digest in read:
        values = (digest, e.source, e.status, list(e.problems), e.doc_type, e.supplier_name, e.supplier_tax_id,
                  e.number, e.issue_date, e.due_date, e.currency, e.po_number, e.related_invoice_number,
                  e.subtotal, e.tax, e.total)
        ids[e.file] = conn.execute(sql, (batch_id, e.file, *values)).fetchone()[0]
    return ids


def save_payments(conn, batch_id: int, rows: list[dict[str, str]]) -> dict[str, int]:
    """Insert or update one row per payment in the bank export."""
    sql = _upsert("payments", ("batch_id", "payment_ref"), PAYMENT_FIELDS)
    ids = {}
    for row in rows:
        values = (date.fromisoformat(row["payment_date"]), row["payee"], Decimal(row["amount"]),
                  row["currency"], row.get("reference") or "", row.get("method") or None)
        ids[row["payment_id"]] = conn.execute(sql, (batch_id, row["payment_id"], *values)).fetchone()[0]
    return ids


def load_extraction(conn, document_id: int) -> Extraction | None:
    """One stored document as an Extraction, for a reviewer to correct."""
    row = conn.execute(
        f"SELECT file_name, reader, problems, {', '.join(DOCUMENT_FIELDS[4:])} FROM documents WHERE id = %s",
        (document_id,),
    ).fetchone()
    if row is None:
        return None
    values = dict(zip(DOCUMENT_FIELDS[4:], row[3:]))
    return Extraction(file=row[0], source=row[1], problems=list(row[2]), **values)


def update_document(conn, document_id: int, e: Extraction) -> None:
    """Store a reviewer's corrected fields and the result of checking them again."""
    columns = DOCUMENT_FIELDS[1:]   # everything except the file hash
    values = (e.source, e.status, list(e.problems), e.doc_type, e.supplier_name, e.supplier_tax_id, e.number,
              e.issue_date, e.due_date, e.currency, e.po_number, e.related_invoice_number,
              e.subtotal, e.tax, e.total)
    assignments = ", ".join(f"{c} = %s" for c in columns)
    conn.execute(f"UPDATE documents SET {assignments}, loaded_at = now() WHERE id = %s", (*values, document_id))


def load_for_matching(conn, batch_id: int) -> tuple[list[Document], list[Payment]]:
    documents = [
        Document(id=r[0], doc_type=r[1], supplier_name=r[2], number=r[3], issue_date=r[4], due_date=r[5],
                 currency=r[6], total=r[7], related_invoice_number=r[8], po_number=r[9])
        for r in conn.execute(
            "SELECT id, doc_type, supplier_name, number, issue_date, due_date, currency, total, "
            "related_invoice_number, po_number FROM documents WHERE batch_id = %s ORDER BY id", (batch_id,))
    ]
    payments = [
        Payment(id=r[0], payment_date=r[1], payee=r[2], amount=r[3], currency=r[4], reference=r[5])
        for r in conn.execute(
            "SELECT id, payment_date, payee, amount, currency, reference FROM payments "
            "WHERE batch_id = %s ORDER BY id", (batch_id,))
    ]
    return documents, payments


def save_run(conn, batch_id: int, as_of: date, result: Reconciliation, started_at: datetime,
             documents: int, payments: int) -> int:
    run_id = conn.execute(
        "INSERT INTO match_runs (batch_id, as_of, started_at) VALUES (%s, %s, %s) RETURNING id",
        (batch_id, as_of, started_at),
    ).fetchone()[0]
    for m in result.matches:
        conn.execute(
            "INSERT INTO matches (run_id, payment_id, document_id, allocated, rule) VALUES (%s, %s, %s, %s, %s)",
            (run_id, m.payment_id, m.document_id, m.allocated, m.rule),
        )
    for f in result.flags:
        conn.execute(
            "INSERT INTO flags (run_id, document_id, payment_id, flag, reason) VALUES (%s, %s, %s, %s, %s)",
            (run_id, f.document_id, f.payment_id, f.flag, f.reason),
        )
    conn.execute(
        "UPDATE match_runs SET finished_at = now(), documents = %s, payments = %s, "
        "matched_payments = %s, flags = %s WHERE id = %s",
        (documents, payments, len({m.payment_id for m in result.matches}), len(result.flags), run_id),
    )
    return run_id


def match_batch(conn, batch_id: int, as_of: date) -> tuple[int, Reconciliation]:
    """Run the matching rules on everything stored for a batch and save the run. This is the daily job."""
    started = datetime.now(timezone.utc)
    documents, payments = load_for_matching(conn, batch_id)
    result = reconcile(documents, payments, as_of)
    run_id = save_run(conn, batch_id, as_of, result, started, len(documents), len(payments))
    conn.commit()
    return run_id, result


def summary(conn, batch_name: str) -> dict:
    """Counts from the reporting views for the batch's latest run."""
    def counts(sql: str) -> dict[str, int]:
        return {row[0]: row[1] for row in conn.execute(sql, (batch_name,))}

    return {
        "documents": counts("SELECT outcome, count(*) FROM document_status WHERE batch = %s "
                            "GROUP BY outcome ORDER BY outcome"),
        "payments": counts("SELECT outcome, count(*) FROM payment_status WHERE batch = %s "
                           "GROUP BY outcome ORDER BY outcome"),
        "flags": counts("SELECT flag, count(*) FROM exceptions WHERE batch = %s GROUP BY flag ORDER BY flag"),
    }
