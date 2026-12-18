"""Sanity checks on an extraction. Anything that fails goes to a person for review."""

from __future__ import annotations

from decimal import Decimal

from .model import AMOUNT_FIELDS, Extraction

KNOWN_CURRENCIES = {"GBP", "EUR", "USD"}
REQUIRED = ("doc_type", "supplier_name", "number", "issue_date", "currency", "total")
MAX_TERMS_DAYS = 120   # longer than this between issue and due date usually means a misread date


def validate(extraction: Extraction) -> Extraction:
    """Add a problem to ``extraction.problems`` for each check that fails, and return it."""
    e = extraction
    if e.is_empty():
        if not e.problems:
            e.problems.append("Nothing could be read from this document")
        return e

    missing = [name for name in REQUIRED if getattr(e, name) is None]
    if e.doc_type == "invoice" and e.due_date is None:
        missing.append("due_date")
    if missing:
        e.problems.append("Missing: " + ", ".join(missing))

    if None not in (e.subtotal, e.tax, e.total) and abs(e.subtotal + e.tax - e.total) > Decimal("0.01"):
        e.problems.append(f"Subtotal {e.subtotal} plus tax {e.tax} doesn't equal the total {e.total}")
    for name in AMOUNT_FIELDS:
        value = getattr(e, name)
        if value is not None and value < 0:
            e.problems.append(f"{name} is negative")

    if e.issue_date and e.due_date:
        days = (e.due_date - e.issue_date).days
        if days < 0:
            e.problems.append("The due date is before the issue date")
        elif days > MAX_TERMS_DAYS:
            e.problems.append(f"{days} days between issue and due date: check the dates were read the right way round")

    if e.currency is not None and e.currency not in KNOWN_CURRENCIES:
        e.problems.append(f"Unexpected currency {e.currency}")
    return e
