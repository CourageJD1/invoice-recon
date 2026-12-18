"""Builds the Excel workbook a person fills in during the manual timing run."""

from __future__ import annotations

import csv
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from .layout import (
    CHECKPOINTS,
    CURRENCY_CHOICES,
    DEFAULT_MONTHLY_VOLUME,
    EXAMPLE_LABEL,
    EXAMPLE_ROW,
    FIRST_DATA_ROW,
    FLAG_CHOICES,
    FLAG_MEANINGS,
    HEADER_ROW,
    INVOICE_COLUMNS,
    INVOICE_SHEET,
    PAYMENT_COLUMNS,
    PAYMENT_SHEET,
    PHASE_ENDS,
    START_SHEET,
    TYPE_CHOICES,
    VOLUME_LABEL,
    WORKBOOK_NAME,
)

FONT = "Arial"
BASE = Font(name=FONT, size=10)
BOLD = Font(name=FONT, size=10, bold=True)
NOTE = Font(name=FONT, size=10, italic=True, color="595959")
TITLE = Font(name=FONT, size=14, bold=True)
SECTION = Font(name=FONT, size=11, bold=True, color="1F3864")
HEADER_FONT = Font(name=FONT, size=10, bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
EXAMPLE_FONT = Font(name=FONT, size=10, italic=True, color="808080")
LINK_FONT = Font(name=FONT, size=10, color="0563C1", underline="single")
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

FORMATS = {
    "text": "@", "type": "@", "currency": "@", "flag": "@",
    "date": "yyyy-mm-dd", "amount": "#,##0.00",
}
DROPDOWNS = {"type": TYPE_CHOICES, "currency": CURRENCY_CHOICES, "flag": FLAG_CHOICES}
HEADER_HINTS = {
    "supplier": "Supplier name as printed.",
    "number": "Invoice or credit note number exactly as printed.",
    "issue_date": "Type as YYYY-MM-DD. Watch out: US suppliers print month first.",
    "due_date": "Type as YYYY-MM-DD. Leave blank for credit notes.",
    "net": "Amount before tax, as a plain number: 1.234,56 becomes 1234.56.",
    "tax": "VAT or sales tax amount. 0 if none.",
    "total": "Total as printed. Credit notes stay positive.",
    "invoices": "Number(s) of the invoice(s) this payment pays. Separate several with commas. "
                "Blank if it pays nothing in this batch.",
    "flag": "Pick a flag from the list for anything with a problem. Blank or OK means no problem.",
}

INVOICE_EXAMPLE = {
    "file": EXAMPLE_LABEL, "supplier": "Example Stationers Ltd", "type": "Invoice",
    "number": "INV-00123", "issue_date": date(2026, 9, 3), "due_date": date(2026, 10, 3),
    "currency": "GBP", "net": 100.0, "tax": 20.0, "total": 120.0, "po_number": "PO-01234",
    "flag": "OK", "note": "Dates as YYYY-MM-DD, amounts as 1234.56",
}
PAYMENT_EXAMPLE = {
    "payment_id": EXAMPLE_LABEL, "payment_date": date(2026, 10, 1), "payee": "EXAMPLE STATIONERS",
    "amount": 240.0, "currency": "GBP", "reference": "INV 123/124", "method": "BACS",
    "invoices": "INV-00123, INV-00124", "flag": "OK",
    "note": "One payment for two invoices: separate the numbers with commas",
}


def build_workbook(batch_dir: Path, *, force: bool = False) -> Path:
    """Write ``manual_timing_sheet.xlsx`` into a generated batch folder."""
    batch_dir = Path(batch_dir)
    out = batch_dir / WORKBOOK_NAME
    if out.exists() and not force:
        raise FileExistsError(
            f"{out} already exists and may hold a finished run. Pass --force to replace it."
        )
    manifest = json.loads((batch_dir / "manifest.json").read_text(encoding="utf-8"))
    files = sorted(p.name for p in (batch_dir / "invoices").glob("*.pdf"))
    with open(batch_dir / "payments.csv", encoding="utf-8", newline="") as f:
        payments = list(csv.DictReader(f))

    wb = Workbook()
    _start_sheet(wb.active, manifest, len(files), len(payments))
    _invoice_sheet(wb.create_sheet(INVOICE_SHEET), files)
    _payment_sheet(wb.create_sheet(PAYMENT_SHEET), payments)
    wb.calculation.fullCalcOnLoad = True   # Excel works out every formula when the file opens
    wb.save(out)
    return out


# ----- Start here -------------------------------------------------------------

def _put(ws: Worksheet, ref: str, value, font: Font = BASE, fmt: str | None = None,
         fill: PatternFill | None = None):
    cell = ws[ref]
    cell.value = value
    cell.font = font
    if fmt:
        cell.number_format = fmt
    if fill:
        cell.fill = fill
        cell.border = BOX
    return cell


def _start_sheet(ws: Worksheet, manifest: dict, n_docs: int, n_payments: int) -> None:
    ws.title = START_SHEET
    ws.sheet_view.showGridLines = False
    for letter, width in zip("ABCDEF", (46, 11, 11, 11, 16, 34)):
        ws.column_dimensions[letter].width = width

    batch = manifest["batch"]
    _put(ws, "A1", f"Manual reconciliation run: batch {batch}", TITLE)
    _put(ws, "A2", f"Statement date {manifest['as_of']}   |   {n_docs} documents   |   {n_payments} payments")
    _put(ws, "A3", "Yellow cells are yours to fill in. Everything else is set up for you.", NOTE)

    row = 5
    _put(ws, f"A{row}", "How to do the run", SECTION)
    steps = (
        "1. Read benchmark/METHOD.md once. Don't open any file of this batch before the stopwatch starts.",
        "2. Start a stopwatch. Pause it only for breaks, and note them under Run details.",
        "3. Phase 1: on the Invoices tab, click each file name to open the PDF and type its details.",
        "4. Note the stopwatch reading after 10, 20, 30, 40 and 50 documents in the timing table.",
        "5. Phase 2: on the Payments tab, type the number of the invoice each payment pays.",
        "6. Phase 3: set a Flag on every document and payment with a problem. Clean ones stay blank.",
        "7. Stop the stopwatch, note the final reading and save. Don't change entries after that.",
        f"8. Then score it: python -m recon.benchmark score --batch {batch}",
    )
    rules = (
        "Overdue means the due date is before the statement date and nothing has been paid.",
        "Dates as YYYY-MM-DD. Amounts as plain numbers (1.234,56 becomes 1234.56). "
        "Credit notes stay positive.",
        "Excel features (filters, Find, SUMIF, VLOOKUP) are allowed. Scripts, OCR and AI tools are not.",
    )
    for text in steps:
        row += 1
        _put(ws, f"A{row}", text)
    row += 1
    for text in rules:
        row += 1
        _put(ws, f"A{row}", text, NOTE)

    row += 2
    _put(ws, f"A{row}", "Flags", SECTION)
    row += 1
    for ref, text in ((f"A{row}", "Flag"), (f"B{row}", "Meaning"), (f"F{row}", "Put it on")):
        _put(ws, ref, text, BOLD)
    for code, meaning, where in FLAG_MEANINGS:
        row += 1
        _put(ws, f"A{row}", code)
        _put(ws, f"B{row}", meaning)
        _put(ws, f"F{row}", where)

    row += 2
    _put(ws, f"A{row}", "Run details", SECTION)
    for label, fmt in (("Date of run", "yyyy-mm-dd"), ("Done by", "@"), ("Breaks and interruptions", "@")):
        row += 1
        _put(ws, f"A{row}", label)
        _put(ws, f"B{row}", None, fmt=fmt, fill=INPUT_FILL)

    row += 2
    _put(ws, f"A{row}", "Timing (one stopwatch, paused only for breaks)", SECTION)
    row += 1
    for letter, text in zip("ABCDE", ("Checkpoint", "Hours", "Minutes", "Seconds", "Elapsed (min)")):
        _put(ws, f"{letter}{row}", text, HEADER_FONT, fill=HEADER_FILL)
    elapsed = {}
    for label in CHECKPOINTS:
        row += 1
        _put(ws, f"A{row}", label)
        for letter in "BCD":
            _put(ws, f"{letter}{row}", None, fmt="0", fill=INPUT_FILL)
        _put(ws, f"E{row}", f'=IF(COUNT(B{row}:D{row})=0,"",B{row}*60+C{row}+D{row}/60)', fmt="0.0")
        elapsed[label] = f"E{row}"

    p1, p2, p3 = (elapsed[label] for label in PHASE_ENDS)
    row += 2
    summary_top = row
    summary = (
        ("Phase 1: keying documents (min)", f'=IF({p1}="","",{p1})', "0.0"),
        ("Phase 2: matching payments (min)", f'=IF(OR({p2}="",{p1}=""),"",{p2}-{p1})', "0.0"),
        ("Phase 3: setting flags (min)", f'=IF(OR({p3}="",{p2}=""),"",{p3}-{p2})', "0.0"),
        ("Total (min)", f'=IF({p3}="","",{p3})', "0.0"),
        ("Documents", n_docs, "0"),
        ("Minutes per document", f'=IF(B{summary_top + 3}="","",B{summary_top + 3}/B{summary_top + 4})', "0.00"),
        (VOLUME_LABEL, DEFAULT_MONTHLY_VOLUME, "#,##0"),
        ("Hours per month at that volume",
         f'=IF(B{summary_top + 5}="","",B{summary_top + 5}*B{summary_top + 6}/60)', "0.0"),
    )
    for label, value, fmt in summary:
        _put(ws, f"A{row}", label, BOLD if label.startswith("Total") else BASE)
        if label == VOLUME_LABEL:
            cell = _put(ws, f"B{row}", value, fmt=fmt, fill=INPUT_FILL)
            cell.comment = Comment("Your assumption: the monthly invoice volume you want to quote. "
                                   "Change it freely.", "benchmark")
        else:
            cell = _put(ws, f"B{row}", value, fmt=fmt)
            if label == "Documents":
                cell.comment = Comment("From the batch's manifest.json.", "benchmark")
        row += 1
    _put(ws, f"A{row + 1}", "Grey cells work themselves out. The scorer recomputes them from your "
                            "stopwatch readings.", NOTE)


# ----- Invoices and Payments ---------------------------------------------------

def _header(ws: Worksheet, columns: tuple) -> None:
    for c, (key, title, width, _kind) in enumerate(columns, 1):
        cell = ws.cell(HEADER_ROW, c, title)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.border = BOX
        cell.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(c)].width = width
        if key in HEADER_HINTS:
            cell.comment = Comment(HEADER_HINTS[key], "benchmark")
    ws.row_dimensions[HEADER_ROW].height = 20


def _example_row(ws: Worksheet, columns: tuple, values: dict) -> None:
    for c, (key, _title, _width, kind) in enumerate(columns, 1):
        cell = ws.cell(EXAMPLE_ROW, c, values.get(key))
        cell.font = EXAMPLE_FONT
        cell.border = BOX
        if kind in ("date", "given_date"):
            cell.number_format = "yyyy-mm-dd"
        elif kind in ("amount", "given_amount"):
            cell.number_format = "#,##0.00"


def _input_cell(cell, kind: str) -> None:
    cell.fill = INPUT_FILL
    cell.font = BASE
    cell.number_format = FORMATS[kind]


def _dropdowns(ws: Worksheet, columns: tuple, first: int, last: int) -> None:
    for c, (_key, _title, _width, kind) in enumerate(columns, 1):
        if kind not in DROPDOWNS:
            continue
        rule = DataValidation(
            type="list",
            formula1='"' + ",".join(DROPDOWNS[kind]) + '"',
            allow_blank=True,
            showErrorMessage=True,
            errorTitle="Pick from the list",
            error="Choose one of the values in the list, or leave the cell blank.",
        )
        letter = get_column_letter(c)
        rule.add(f"{letter}{first}:{letter}{last}")
        ws.add_data_validation(rule)


def _finish_table(ws: Worksheet, columns: tuple, last_row: int) -> None:
    _dropdowns(ws, columns, FIRST_DATA_ROW, last_row)
    ws.freeze_panes = ws.cell(FIRST_DATA_ROW, 2)   # header, example row and first column stay put
    ws.auto_filter.ref = f"A{HEADER_ROW}:{get_column_letter(len(columns))}{last_row}"


def _invoice_sheet(ws: Worksheet, files: list[str]) -> None:
    _header(ws, INVOICE_COLUMNS)
    _example_row(ws, INVOICE_COLUMNS, INVOICE_EXAMPLE)
    for i, name in enumerate(files):
        r = FIRST_DATA_ROW + i
        for c, (key, _title, _width, kind) in enumerate(INVOICE_COLUMNS, 1):
            cell = ws.cell(r, c)
            if key == "file":
                cell.value = name
                cell.hyperlink = f"invoices/{name}"
                cell.font = LINK_FONT
            else:
                _input_cell(cell, kind)
            cell.border = BOX
    _finish_table(ws, INVOICE_COLUMNS, FIRST_DATA_ROW + len(files) - 1)


def _payment_sheet(ws: Worksheet, payments: list[dict[str, str]]) -> None:
    _header(ws, PAYMENT_COLUMNS)
    _example_row(ws, PAYMENT_COLUMNS, PAYMENT_EXAMPLE)
    for i, payment in enumerate(payments):
        r = FIRST_DATA_ROW + i
        for c, (key, _title, _width, kind) in enumerate(PAYMENT_COLUMNS, 1):
            cell = ws.cell(r, c)
            if kind == "given_date":
                cell.value = date.fromisoformat(payment[key])
                cell.number_format = "yyyy-mm-dd"
                cell.font = BASE
            elif kind == "given_amount":
                cell.value = float(Decimal(payment[key]))
                cell.number_format = "#,##0.00"
                cell.font = BASE
            elif kind == "given":
                cell.value = payment[key]
                cell.number_format = "@"      # keeps references like 20260437 as text
                cell.font = BASE
            else:
                _input_cell(cell, kind)
            cell.border = BOX
    _finish_table(ws, PAYMENT_COLUMNS, FIRST_DATA_ROW + len(payments) - 1)
