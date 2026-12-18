"""What a reader pulls out of one supplier document."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import date
from decimal import Decimal

DATE_FIELDS = ("issue_date", "due_date")
AMOUNT_FIELDS = ("subtotal", "tax", "total")
DATA_FIELDS = (
    "doc_type", "supplier_name", "supplier_tax_id", "number", "issue_date", "due_date",
    "currency", "po_number", "related_invoice_number", "subtotal", "tax", "total",
)


@dataclass
class Extraction:
    file: str
    source: str                          # the reader, e.g. "rules" or "claude:claude-haiku-5-5"
    doc_type: str | None = None          # "invoice" or "credit_note"
    supplier_name: str | None = None
    supplier_tax_id: str | None = None
    number: str | None = None
    issue_date: date | None = None
    due_date: date | None = None
    currency: str | None = None
    po_number: str | None = None
    related_invoice_number: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    problems: list[str] = field(default_factory=list)
    usage: dict[str, int] | None = None  # API tokens, when a model read the document
    retry: bool = False                  # a temporary failure: try this document again later
    from_cache: bool = False

    @property
    def status(self) -> str:
        return "ok" if not self.problems else "needs_review"

    def is_empty(self) -> bool:
        return all(getattr(self, name) is None for name in DATA_FIELDS)

    def to_dict(self) -> dict:
        data = asdict(self)
        for name in DATE_FIELDS:
            data[name] = data[name].isoformat() if data[name] else None
        for name in AMOUNT_FIELDS:
            data[name] = None if data[name] is None else str(data[name])
        data["status"] = self.status
        return data

    @classmethod
    def from_dict(cls, data: dict) -> Extraction:
        known = {f.name for f in fields(cls)}
        values = {k: v for k, v in data.items() if k in known}
        for name in DATE_FIELDS:
            if values.get(name):
                values[name] = date.fromisoformat(values[name])
        for name in AMOUNT_FIELDS:
            if values.get(name) is not None:
                values[name] = Decimal(values[name])
        return cls(**values)

    def as_row(self) -> dict:
        """The shape ``recon.fieldcheck.check_document`` compares with the answer key."""
        kind = {"invoice": "Invoice", "credit_note": "Credit note"}.get(self.doc_type or "")
        return {
            "supplier": self.supplier_name,
            "type": kind,
            "number": self.number,
            "issue_date": self.issue_date,
            "due_date": self.due_date,
            "currency": self.currency,
            "net": self.subtotal,
            "tax": self.tax,
            "total": self.total,
            "po_number": self.po_number,
        }
