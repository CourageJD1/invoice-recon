"""Reads invoice fields from a PDF's text layer by looking for printed labels.

This is the free reader. It works the way template-based invoice capture does:
find "Invoice no.", "Due date", "Total" and so on, then read the value next to
them. It's instant and costs nothing, but it can't read a scan (no text layer)
and it only knows the labels listed here. Anything it can't read properly goes
to review.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from recon.fieldcheck import parse_amount

from .model import Extraction

NAME = "rules"

MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}

NUMBER_LABELS = ("Invoice no.", "Invoice number", "Invoice #", "Credit note no.",
                 "Credit note number", "Number")
ISSUE_LABELS = ("Date of issue", "Invoice date", "Issue date", "Date")
DUE_LABELS = ("Due date", "Payment due", "Due")
RELATED_LABELS = ("Invoice ref.", "Credits invoice", "For invoice", "Against", "Re invoice")
SUBTOTAL_LABELS = ("Subtotal", "Net amount", "Net total", "Net")
TOTAL_LABELS = ("Total due", "Total amount", "Total credit", "Amount due", "Total")
TAX_LABELS = ("Sales tax", "VAT", "MwSt.", "TVA", "BTW", "IVA", "Tax")
TAX_ID_LABELS = ("VAT Reg. No.", "VAT Registration", "VAT No.", "USt-IdNr.", "N° TVA",
                 "BTW-nr.", "P. IVA", "EIN", "Tax ID")

TITLE_RE = re.compile(r"^(INVOICE|CREDIT NOTE)\s+(\S.*)$", re.IGNORECASE)
CREDIT_RE = re.compile(r"^credit note\b", re.IGNORECASE)
INVOICE_RE = re.compile(r"^(tax\s+)?invoice\b", re.IGNORECASE)
PO_RE = re.compile(r"\bPO-\d{3,8}\b")
MONEY_RE = re.compile(r"-?\d{1,3}(?:[.,]\d{3})*[.,]\d{2}(?!\d)")
CURRENCY_HINTS = (("£", "GBP"), ("€", "EUR"), ("$", "USD"), ("GBP", "GBP"), ("EUR", "EUR"), ("USD", "USD"))


def pdf_lines(pdf_bytes: bytes) -> list[str]:
    """Text of every page, one entry per printed line, blank lines dropped."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(pdf_bytes)
    lines: list[str] = []
    try:
        for page in pdf:
            textpage = page.get_textpage()
            lines += textpage.get_text_range().splitlines()
            textpage.close()
            page.close()
    finally:
        pdf.close()
    return [line.strip() for line in lines if line.strip()]


def parse_printed_date(value: str, *, month_first: bool) -> date | None:
    """Reads 03/10/2026, 03.10.2026, 03/10/26, 3 October 2026, 03-Oct-2026, Oct 3, 2026 or 2026-10-03.

    For all-number dates where both parts could be a month, ``month_first`` decides (US style).
    """
    v = value.strip()
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", v):
        year, month, day = (int(g) for g in m.groups())
    elif m := re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})", v):
        a, b, year = (int(g) for g in m.groups())
        year += 2000 if year < 100 else 0
        if a > 12 or (b <= 12 and not month_first):
            day, month = a, b
        else:
            month, day = a, b
    elif m := re.fullmatch(r"(\d{1,2})[\s\-]([A-Za-z]{3,9})\.?[\s\-,]+(\d{4})", v):
        day, month, year = int(m[1]), MONTHS.get(m[2][:3].lower()), int(m[3])
    elif m := re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", v):
        month, day, year = MONTHS.get(m[1][:3].lower()), int(m[2]), int(m[3])
    else:
        return None
    try:
        return date(year, month, day)
    except (TypeError, ValueError):
        return None


def _label_pattern(label: str) -> re.Pattern:
    return re.compile(r"^" + re.escape(label) + r"(?=[\s:]|$)\s*:?\s*(.*)$", re.IGNORECASE)


def _after(lines: list[str], labels: tuple[str, ...]) -> Iterator[tuple[str, int]]:
    """(value, line index) for every place a label appears, in label priority order.

    The value is the rest of the label's line, or the next line when the label
    stands on a line of its own.
    """
    for label in labels:
        pattern = _label_pattern(label)
        for i, line in enumerate(lines):
            m = pattern.match(line)
            if not m:
                continue
            value = m.group(1).strip()
            if value:
                yield value, i
            elif i + 1 < len(lines):
                yield lines[i + 1], i + 1


def _first_with_digit(lines: list[str], labels: tuple[str, ...]) -> str | None:
    return next((v for v, _ in _after(lines, labels) if re.search(r"\d", v) and len(v) <= 40), None)


def _amount(lines: list[str], labels: tuple[str, ...], *, percent: bool = False) -> tuple[Decimal | None, int | None]:
    for value, i in _after(lines, labels):
        if percent and "%" not in value:
            continue
        found = MONEY_RE.findall(value)
        if found:
            return parse_amount(found[-1]), i
    return None, None


def _currency(lines: list[str], total_line: int | None) -> str | None:
    places = ([lines[total_line]] if total_line is not None else []) + lines
    for place in places:
        for hint, currency in CURRENCY_HINTS:
            if hint in place:
                return currency
    return None


def _date(lines: list[str], labels: tuple[str, ...], month_first: bool) -> date | None:
    for value, _ in _after(lines, labels):
        found = parse_printed_date(value, month_first=month_first)
        if found:
            return found
    return None


class RulesReader:
    name = NAME

    def read(self, pdf_bytes: bytes, filename: str) -> Extraction:
        lines = pdf_lines(pdf_bytes)
        result = Extraction(file=filename, source=self.name)
        if not lines:
            result.problems.append("No text layer: the PDF looks like a scan, which the rules reader can't read")
            return result

        if any(CREDIT_RE.match(line) for line in lines):
            result.doc_type = "credit_note"
        elif any(INVOICE_RE.match(line) for line in lines):
            result.doc_type = "invoice"

        result.supplier_name = lines[0]
        result.supplier_tax_id = next((v for v, _ in _after(lines, TAX_ID_LABELS)), None)
        result.number = _first_with_digit(lines, NUMBER_LABELS)
        if result.number is None:
            titled = (TITLE_RE.match(line) for line in lines)
            result.number = next((m[2].strip() for m in titled if m and re.search(r"\d", m[2])), None)
        result.related_invoice_number = _first_with_digit(lines, RELATED_LABELS)
        po = next((m[0] for line in lines if (m := PO_RE.search(line))), None)
        result.po_number = po

        result.subtotal, _ = _amount(lines, SUBTOTAL_LABELS)
        result.tax, _ = _amount(lines, TAX_LABELS, percent=True)
        result.total, total_line = _amount(lines, TOTAL_LABELS)
        result.currency = _currency(lines, total_line)

        month_first = result.currency == "USD"
        result.issue_date = _date(lines, ISSUE_LABELS, month_first)
        result.due_date = _date(lines, DUE_LABELS, month_first)
        return result
