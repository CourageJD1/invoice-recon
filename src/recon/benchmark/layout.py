"""Layout of the manual timing workbook, shared by the builder and the scorer."""

from __future__ import annotations

from recon import flags

WORKBOOK_NAME = "manual_timing_sheet.xlsx"
SCORE_NAME = "manual_score.json"

START_SHEET = "Start here"
INVOICE_SHEET = "Invoices"
PAYMENT_SHEET = "Payments"

HEADER_ROW = 1
EXAMPLE_ROW = 2
FIRST_DATA_ROW = 3
EXAMPLE_LABEL = "EXAMPLE (ignore)"

FLAG_CHOICES = ("OK", *flags.ALL_FLAGS)
TYPE_CHOICES = ("Invoice", "Credit note")
CURRENCY_CHOICES = ("GBP", "EUR", "USD")

# (key, header, column width, kind). "given" columns are filled in by the builder;
# every other kind is typed in by the person doing the run.
INVOICE_COLUMNS = (
    ("file", "File", 18, "given"),
    ("supplier", "Supplier", 34, "text"),
    ("type", "Type", 13, "type"),
    ("number", "Number", 18, "text"),
    ("issue_date", "Issue date", 13, "date"),
    ("due_date", "Due date", 13, "date"),
    ("currency", "Currency", 10, "currency"),
    ("net", "Net", 13, "amount"),
    ("tax", "Tax", 12, "amount"),
    ("total", "Total", 13, "amount"),
    ("po_number", "PO number", 13, "text"),
    ("flag", "Flag", 24, "flag"),
    ("note", "Note", 44, "text"),
)

PAYMENT_COLUMNS = (
    ("payment_id", "Payment ID", 18, "given"),
    ("payment_date", "Date", 12, "given_date"),
    ("payee", "Payee", 36, "given"),
    ("amount", "Amount", 13, "given_amount"),
    ("currency", "Currency", 10, "given"),
    ("reference", "Reference", 32, "given"),
    ("method", "Method", 15, "given"),
    ("invoices", "Invoice number(s)", 32, "text"),
    ("flag", "Flag", 24, "flag"),
    ("note", "Note", 44, "text"),
)

# Timing table on the Start here tab. The scorer finds these rows by their labels.
CHECKPOINTS = (
    "10 documents keyed",
    "20 documents keyed",
    "30 documents keyed",
    "40 documents keyed",
    "50 documents keyed (phase 1 done)",
    "Payments matched (phase 2 done)",
    "Flags set, run finished (phase 3 done)",
)
PHASE_ENDS = (CHECKPOINTS[4], CHECKPOINTS[5], CHECKPOINTS[6])
VOLUME_LABEL = "Monthly volume (documents)"
DEFAULT_MONTHLY_VOLUME = 500

FLAG_MEANINGS = (
    ("OK", "No problem (leaving the cell blank means the same)", "anything"),
    (flags.AMOUNT_MISMATCH, "Paid, but for the wrong amount", "the invoice and the payment"),
    (flags.MISSING_PAYMENT, "Overdue and nothing paid", "the invoice"),
    (flags.DUPLICATE_INVOICE, "The same invoice number received twice", "both copies"),
    (flags.SUSPECTED_DUPLICATE, "Same supplier and amount billed again under a new number",
     "both invoices"),
    (flags.UNMATCHED_PAYMENT, "A payment that belongs to no invoice in this batch", "the payment"),
    (flags.DUPLICATE_PAYMENT, "The same invoice paid twice", "the invoice and both payments"),
)


def column_index(columns: tuple, key: str) -> int:
    """1-based column number of ``key``."""
    for i, column in enumerate(columns, 1):
        if column[0] == key:
            return i
    raise KeyError(key)
