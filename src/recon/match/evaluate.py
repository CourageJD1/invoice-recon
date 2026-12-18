"""The whole pipeline in memory on a generated batch: read the PDFs, match, grade.

Grading goes through ``recon.grading``, the same as the manual workbook, so the
tool and the manual run are scored by the same rules.
"""

from __future__ import annotations

import csv
import json
import time
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

from recon.extract.evaluate import load_answer_key
from recon.extract.model import Extraction
from recon.extract.pipeline import ExtractionCache, Reader, file_digest, read_document
from recon.grading import grade, report_lines

from .engine import Document, Payment, Reconciliation, primary_flag, reconcile


def read_batch(batch_dir: Path, reader: Reader, cache: ExtractionCache | None = None) -> list[tuple[Extraction, str]]:
    """Every PDF in the batch's invoices folder, read and checked, with its SHA-256."""
    read = []
    for path in sorted((Path(batch_dir) / "invoices").glob("*.pdf")):
        pdf = path.read_bytes()
        read.append((read_document(pdf, path.name, reader, cache), file_digest(pdf)))
    return read


def read_payments(batch_dir: Path) -> list[dict[str, str]]:
    """The bank export's rows, after checking the dates and amounts can be read."""
    with open(Path(batch_dir) / "payments.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for line, row in enumerate(rows, start=2):
        try:
            date.fromisoformat(row["payment_date"])
        except ValueError:
            raise ValueError(
                f"payments.csv line {line}: the date {row['payment_date']!r} isn't written as YYYY-MM-DD. "
                "If the file was opened and saved in Excel, Excel rewrites dates in the computer's own "
                "format. Generate the batch again or restore the original file."
            ) from None
        try:
            Decimal(row["amount"])
        except ArithmeticError:
            raise ValueError(f"payments.csv line {line}: the amount {row['amount']!r} isn't a number") from None
    return rows


def batch_as_of(batch_dir: Path) -> date:
    manifest = json.loads((Path(batch_dir) / "manifest.json").read_text(encoding="utf-8"))
    return date.fromisoformat(manifest["as_of"])


def to_document(e: Extraction, id=None) -> Document:
    return Document(id=e.file if id is None else id, doc_type=e.doc_type, supplier_name=e.supplier_name,
                    number=e.number, issue_date=e.issue_date, due_date=e.due_date, currency=e.currency,
                    total=e.total, related_invoice_number=e.related_invoice_number, po_number=e.po_number)


def to_payment(row: dict[str, str], id=None) -> Payment:
    return Payment(id=row["payment_id"] if id is None else id,
                   payment_date=date.fromisoformat(row["payment_date"]), payee=row["payee"],
                   amount=Decimal(row["amount"]), currency=row["currency"], reference=row.get("reference") or "")


def grading_rows(extractions: list[Extraction], payment_rows: list[dict[str, str]], result: Reconciliation,
                 doc_ids: dict | None = None, pay_ids: dict | None = None) -> tuple[dict, dict]:
    """The tool's output as the rows ``recon.grading.grade`` expects.

    ``doc_ids`` and ``pay_ids`` map file names and payment IDs to the IDs the
    reconciliation used (database IDs, say); by default they are the same.
    """
    doc_ids = doc_ids or {e.file: e.file for e in extractions}
    pay_ids = pay_ids or {r["payment_id"]: r["payment_id"] for r in payment_rows}
    number_of = {doc_ids[e.file]: e.number for e in extractions}
    doc_flags, pay_flags = result.document_flags(), result.payment_flags()
    documents = {e.file: e.as_row() | {"flag": primary_flag(doc_flags.get(doc_ids[e.file], []))}
                 for e in extractions}
    payments = {}
    for row in payment_rows:
        pid = pay_ids[row["payment_id"]]
        numbers = dict.fromkeys(number_of[d] for d in result.documents_for(pid))
        payments[row["payment_id"]] = {"invoices": ", ".join(n for n in numbers if n),
                                       "flag": primary_flag(pay_flags.get(pid, []))}
    return documents, payments


def evaluate_batch(batch_dir: Path, reader: Reader, *, cache: ExtractionCache | None = None,
                   allow_sealed: bool = False) -> dict:
    batch_dir = Path(batch_dir)
    key = load_answer_key(batch_dir, allow_sealed=allow_sealed)
    as_of = batch_as_of(batch_dir)

    started = time.perf_counter()
    read = read_batch(batch_dir, reader, cache)
    read_done = time.perf_counter()
    extractions = [e for e, _ in read]
    payment_rows = read_payments(batch_dir)
    result = reconcile([to_document(e) for e in extractions], [to_payment(r) for r in payment_rows], as_of)
    match_done = time.perf_counter()

    documents, payments = grading_rows(extractions, payment_rows, result)
    graded = grade(documents, payments, key)
    raised = Counter(row["flag"] for row in [*documents.values(), *payments.values()] if row["flag"])
    return {
        "batch": key["batch"],
        "reader": reader.name,
        "as_of": as_of.isoformat(),
        "documents": len(extractions),
        "payments": len(payment_rows),
        "seconds": {"reading": round(read_done - started, 2), "matching": round(match_done - read_done, 3)},
        "sent_for_review": [e.file for e in extractions if e.status != "ok"],
        "unreadable": list(result.unreadable),
        "flags_raised": dict(sorted(raised.items())),
        "data_entry": graded["data_entry"],
        "matching": graded["matching"],
        "problems": graded["problems"],
        "false_alarms": graded["false_alarms"],
    }


def format_report(result: dict) -> str:
    seconds = result["seconds"]
    lines = [
        f"Reconciliation of batch {result['batch']} with the {result['reader']} reader: "
        f"{result['documents']} documents, {result['payments']} payments",
        f"Time: reading {seconds['reading']:.1f} s, matching {seconds['matching']:.2f} s",
        f"Sent for review after reading: {len(result['sent_for_review'])}"
        + (f" ({len(result['unreadable'])} couldn't be read at all)" if result["unreadable"] else ""),
        "",
    ]
    return "\n".join(lines + report_lines(result))
