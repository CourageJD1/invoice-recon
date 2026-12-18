"""Field-by-field comparison of invoice data with the answer key.

Used to grade both the manual run and the tool's extraction, so both are judged
by the same rules: dates must match exactly, amounts to the cent, invoice numbers
ignoring spaces and case, supplier names allowing a shortened form.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

CHECKED_FIELDS = ("supplier", "type", "number", "issue_date", "due_date", "currency",
                  "net", "tax", "total", "po_number")
LEGAL_SUFFIXES = {"ltd", "limited", "llp", "plc", "gmbh", "sarl", "bv", "srl", "inc", "llc", "and"}


def text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def code(value) -> str:
    """Invoice numbers, currencies and flags: upper case, no spaces."""
    return re.sub(r"\s+", "", text(value)).upper()


def name_words(value) -> set[str]:
    cleaned = re.sub(r"[.'’]", "", text(value).lower())
    return {w for w in re.sub(r"[^a-z0-9]+", " ", cleaned).split() if w not in LEGAL_SUFFIXES}


def parse_amount(value) -> Decimal | None:
    """Reads 1234.5, '1,234.50', '1.234,50', '£1,234.50' or '1.234,50 €'."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value)).quantize(Decimal("0.01"))
    raw = re.sub(r"[^\d,.\-]", "", str(value))
    if not raw:
        return None
    if "," in raw and "." in raw:
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    else:
        # A single separator is a thousands separator only when three digits follow
        # it (1,234 or 1.234) or it appears more than once (1.234.567).
        for sep in ",.":
            if sep in raw:
                head, _, tail = raw.rpartition(sep)
                if raw.count(sep) > 1 or len(tail) == 3:
                    raw = raw.replace(sep, "")
                else:
                    raw = f"{head}.{tail}"
    try:
        return Decimal(raw).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def parse_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = text(value)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    return None


def _amount_ok(value, expected: str, *, blank_is_zero: bool = False) -> bool:
    got = parse_amount(value)
    if got is None and blank_is_zero and text(value) == "":
        got = Decimal("0.00")
    return got is not None and got == Decimal(expected)


def check_document(row: dict, truth: dict) -> dict[str, bool]:
    """Compare one document's values (``row``) with its answer-key entry (``truth``).

    ``row`` keys: supplier, type ("Invoice" or "Credit note"), number, issue_date,
    due_date, currency, net, tax, total, po_number.
    """
    wanted_type = "credit note" if truth["doc_type"] == "credit_note" else "invoice"
    typed_words = name_words(row["supplier"])
    due = date.fromisoformat(truth["due_date"]) if truth["due_date"] else None
    return {
        "supplier": bool(typed_words) and typed_words <= name_words(truth["supplier_name"]),
        "type": text(row["type"]).lower() == wanted_type,
        "number": code(row["number"]) == code(truth["number"]),
        "issue_date": parse_date(row["issue_date"]) == date.fromisoformat(truth["issue_date"]),
        "due_date": parse_date(row["due_date"]) == due and (due is not None or text(row["due_date"]) == ""),
        "currency": code(row["currency"]) == truth["currency"],
        "net": _amount_ok(row["net"], truth["subtotal"]),
        "tax": _amount_ok(row["tax"], truth["tax"], blank_is_zero=True),
        "total": _amount_ok(row["total"], truth["total"]),
        "po_number": code(row["po_number"]) == code(truth["po_number"]),
    }
