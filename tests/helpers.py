"""Shared test helpers."""

from datetime import date
from decimal import Decimal

from recon.extract.model import Extraction


def perfect_extractions(key: dict) -> list[Extraction]:
    """What a reader that gets every field right would return for each document in the answer key."""
    return [
        Extraction(
            file=name, source="perfect", doc_type=t["doc_type"], supplier_name=t["supplier_name"],
            supplier_tax_id=t["supplier_tax_id"], number=t["number"],
            issue_date=date.fromisoformat(t["issue_date"]),
            due_date=date.fromisoformat(t["due_date"]) if t["due_date"] else None,
            currency=t["currency"], po_number=t["po_number"],
            related_invoice_number=t["related_invoice_number"],
            subtotal=Decimal(t["subtotal"]), tax=Decimal(t["tax"]), total=Decimal(t["total"]),
        )
        for name, t in key["documents"].items()
    ]
