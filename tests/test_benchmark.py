import csv
import json
import shutil
from datetime import date, timedelta
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from recon.benchmark.__main__ import main
from recon.benchmark.layout import (
    CHECKPOINTS,
    EXAMPLE_LABEL,
    EXAMPLE_ROW,
    FIRST_DATA_ROW,
    FLAG_CHOICES,
    INVOICE_COLUMNS,
    INVOICE_SHEET,
    PAYMENT_COLUMNS,
    PAYMENT_SHEET,
    SCORE_NAME,
    START_SHEET,
    WORKBOOK_NAME,
    column_index,
)
from recon.benchmark.score import format_report, score_workbook
from recon.fieldcheck import check_document, parse_amount, parse_date
from recon.grading import split_numbers
from recon.benchmark.workbook import build_workbook
from recon.datagen.scenario import generate_batch
from recon.datagen.writer import write_batch

# Stopwatch readings as (hours, minutes, seconds): phase 1 ends at 50 min,
# phase 2 at 75.5 min and the run at 90 min.
READINGS = {
    **{label: (0, 10 * (i + 1), 0) for i, label in enumerate(CHECKPOINTS[:5])},
    CHECKPOINTS[5]: (1, 15, 30),
    CHECKPOINTS[6]: (1, 30, 0),
}
INV = {key: column_index(INVOICE_COLUMNS, key) for key, *_ in INVOICE_COLUMNS}
PAY = {key: column_index(PAYMENT_COLUMNS, key) for key, *_ in PAYMENT_COLUMNS}


@pytest.fixture(scope="module")
def batch_dir(tmp_path_factory):
    batch = generate_batch("T", seed=1001, as_of=date(2026, 10, 31))
    path = write_batch(batch, tmp_path_factory.mktemp("data"), seal_answer_key=False)
    build_workbook(path)
    return path


@pytest.fixture
def key(batch_dir):
    return json.loads((batch_dir / "answer_key.json").read_text(encoding="utf-8"))


@pytest.fixture
def sheet(batch_dir, tmp_path):
    copy = tmp_path / WORKBOOK_NAME
    shutil.copy(batch_dir / WORKBOOK_NAME, copy)
    return copy


def fill_from_key(path, key, readings=READINGS, edit=None):
    """Fill the workbook the way a perfect clerk would, then apply ``edit``."""
    wb = load_workbook(path)
    invoices = wb[INVOICE_SHEET]
    for r in range(FIRST_DATA_ROW, invoices.max_row + 1):
        truth = key["documents"][invoices.cell(r, 1).value]
        values = {
            "supplier": truth["supplier_name"],
            "type": "Credit note" if truth["doc_type"] == "credit_note" else "Invoice",
            "number": truth["number"],
            "issue_date": date.fromisoformat(truth["issue_date"]),
            "due_date": date.fromisoformat(truth["due_date"]) if truth["due_date"] else None,
            "currency": truth["currency"],
            "net": float(truth["subtotal"]),
            "tax": float(truth["tax"]),
            "total": float(truth["total"]),
            "po_number": truth["po_number"],
            "flag": truth["expected_flags"][0] if truth["expected_flags"] else None,
        }
        for field, value in values.items():
            invoices.cell(r, INV[field], value)
    payments = wb[PAYMENT_SHEET]
    for r in range(FIRST_DATA_ROW, payments.max_row + 1):
        truth = key["payments"][payments.cell(r, 1).value]
        numbers = ", ".join(m["number"] for m in truth["expected_matches"])
        payments.cell(r, PAY["invoices"], numbers or None)
        payments.cell(r, PAY["flag"], truth["expected_flags"][0] if truth["expected_flags"] else None)
    start = wb[START_SHEET]
    for r in range(1, start.max_row + 1):
        label = start.cell(r, 1).value
        if label in readings:
            for c, value in zip((2, 3, 4), readings[label]):
                start.cell(r, c, value)
    if edit:
        edit(wb)
    wb.save(path)


def row_of(ws, ident):
    for r in range(FIRST_DATA_ROW, ws.max_row + 1):
        if ws.cell(r, 1).value == ident:
            return r
    raise KeyError(ident)


# ----- the workbook ---------------------------------------------------------------

def test_workbook_lists_every_document_with_a_link(batch_dir, sheet):
    wb = load_workbook(sheet)
    ws = wb[INVOICE_SHEET]
    assert ws.cell(EXAMPLE_ROW, 1).value == EXAMPLE_LABEL
    names = [ws.cell(r, 1).value for r in range(FIRST_DATA_ROW, ws.max_row + 1)]
    assert names == sorted(p.name for p in (batch_dir / "invoices").iterdir())
    for r in range(FIRST_DATA_ROW, ws.max_row + 1):
        assert ws.cell(r, 1).hyperlink.target == f"invoices/{ws.cell(r, 1).value}"


def test_workbook_preloads_the_payments_as_text(batch_dir, sheet):
    with open(batch_dir / "payments.csv", encoding="utf-8", newline="") as f:
        expected = list(csv.DictReader(f))
    ws = load_workbook(sheet)[PAYMENT_SHEET]
    rows = range(FIRST_DATA_ROW, ws.max_row + 1)
    assert [ws.cell(r, 1).value for r in rows] == [p["payment_id"] for p in expected]
    for r, payment in zip(rows, expected):
        assert (ws.cell(r, PAY["reference"]).value or "") == payment["reference"]
        assert Decimal(str(ws.cell(r, PAY["amount"]).value)) == Decimal(payment["amount"])


def test_workbook_has_dropdowns_and_shows_the_statement_date(sheet):
    wb = load_workbook(sheet)
    rules = wb[INVOICE_SHEET].data_validations.dataValidation
    assert any(all(choice in rule.formula1 for choice in FLAG_CHOICES) for rule in rules)
    assert "Statement date 2026-10-31" in wb[START_SHEET]["A2"].value
    labels = {wb[START_SHEET].cell(r, 1).value for r in range(1, wb[START_SHEET].max_row + 1)}
    assert set(CHECKPOINTS) <= labels


def test_workbook_is_never_overwritten_by_accident(batch_dir):
    with pytest.raises(FileExistsError):
        build_workbook(batch_dir)


# ----- scoring ----------------------------------------------------------------------

def test_perfect_run_scores_full_marks(sheet, key):
    fill_from_key(sheet, key)
    result = score_workbook(sheet, key)
    assert result["data_entry"]["documents_all_correct"] == 50
    assert result["data_entry"]["field_accuracy"] == 1.0
    assert result["matching"]["correct"] == result["matching"]["payments"]
    assert result["problems"]["caught"] == result["problems"]["total"] > 0
    assert result["false_alarms"] == []
    time = result["time"]
    assert time["phase_1_keying_min"] == 50.0
    assert time["phase_2_matching_min"] == 25.5
    assert time["phase_3_flagging_min"] == 14.5
    assert time["total_min"] == 90.0
    assert time["minutes_per_document"] == 1.8
    assert time["hours_per_month"] == 15.0


def test_mistakes_are_counted(sheet, key):
    missing = next(c for c in key["cases"] if c["kind"] == "missing_payment")["documents"][0]
    clean_case = next(c for c in key["cases"] if c["kind"] == "clean")
    clean_doc, clean_payment = clean_case["documents"][0], clean_case["payments"][0]

    def edit(wb):
        inv, pay = wb[INVOICE_SHEET], wb[PAYMENT_SHEET]
        r = row_of(inv, clean_doc)
        inv.cell(r, INV["issue_date"]).value += timedelta(days=1)      # keyed a date wrong
        inv.cell(r, INV["flag"], "DUPLICATE_PAYMENT")                   # false alarm
        inv.cell(row_of(inv, missing), INV["flag"]).value = None        # missed a problem
        pay.cell(row_of(pay, clean_payment), PAY["invoices"], "INV-99999")   # wrong match

    fill_from_key(sheet, key, edit=edit)
    result = score_workbook(sheet, key)
    assert result["data_entry"]["documents_all_correct"] == 49
    assert result["data_entry"]["errors"] == [{"document": clean_doc, "fields": ["issue_date"]}]
    assert result["matching"]["wrong"] == [clean_payment]
    assert result["problems"]["caught"] == result["problems"]["total"] - 1
    assert result["problems"]["missed"][0]["kind"] == "missing_payment"
    assert result["false_alarms"] == [{"item": clean_doc, "flag": "DUPLICATE_PAYMENT"}]


def test_sorting_a_tab_does_not_lose_a_row(sheet, key):
    """Sorting in Excel moves the example row down and a real row into its place."""
    def swap_example_down(wb):
        for ws in (wb[INVOICE_SHEET], wb[PAYMENT_SHEET]):
            for c in range(1, ws.max_column + 1):
                example, real = ws.cell(EXAMPLE_ROW, c), ws.cell(FIRST_DATA_ROW + 5, c)
                example.value, real.value = real.value, example.value

    fill_from_key(sheet, key, edit=swap_example_down)
    result = score_workbook(sheet, key)
    assert result["data_entry"]["documents_all_correct"] == 50
    assert result["matching"]["wrong"] == []
    assert result["problems"]["caught"] == result["problems"]["total"]
    assert result["false_alarms"] == []


def test_blank_workbook_scores_nothing(sheet, key):
    result = score_workbook(sheet, key)
    assert result["time"]["total_min"] is None
    assert result["data_entry"]["documents_all_correct"] == 0
    assert result["problems"]["caught"] == 0
    assert "no final stopwatch reading" in format_report(result)


def test_command_line_round_trip(tmp_path, key):
    batch = generate_batch("T", seed=1001, as_of=date(2026, 10, 31))
    batch_dir = write_batch(batch, tmp_path, seal_answer_key=True)
    main(["sheet", "--batch", "T", "--data", str(tmp_path)])
    fill_from_key(batch_dir / WORKBOOK_NAME, key)
    main(["score", "--batch", "T", "--data", str(tmp_path)])   # finds the sealed key via the manifest
    saved = json.loads((batch_dir / SCORE_NAME).read_text(encoding="utf-8"))
    assert saved["problems"]["caught"] == saved["problems"]["total"]


# ----- reading typed values ----------------------------------------------------------

@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        (1234.5, "1234.50"),
        ("1,234.50", "1234.50"),
        ("1.234,50", "1234.50"),
        ("£1,234.50", "1234.50"),
        ("1.234,50 €", "1234.50"),
        ("12,5", "12.5"),
        ("1,234", "1234"),
        ("1.234", "1234"),
        ("1.234.567", "1234567"),
        ("99.9", "99.9"),
        ("", None),
        (None, None),
    ],
)
def test_parse_amount(typed, expected):
    assert parse_amount(typed) == (None if expected is None else Decimal(expected))


def test_parse_date():
    assert parse_date("2026-10-03") == date(2026, 10, 3)
    assert parse_date("03/10/2026") == date(2026, 10, 3)
    assert parse_date("nonsense") is None


def test_split_numbers():
    assert split_numbers("403/2026, 404/2026") == {"403/2026", "404/2026"}
    assert split_numbers("INV-00001 + INV-00002") == {"INV-00001", "INV-00002"}
    assert split_numbers("NC 12/2026") == {"NC12/2026"}
    assert split_numbers("none") == set()
    assert split_numbers(None) == set()


def test_supplier_names_can_be_shortened_but_not_misspelled(key):
    truth = next(d for d in key["documents"].values() if d["doc_type"] == "invoice")
    row = {k: None for k, *_ in INVOICE_COLUMNS}
    first_word = truth["supplier_name"].split()[0]
    assert check_document(row | {"supplier": first_word}, truth)["supplier"]
    assert check_document(row | {"supplier": truth["supplier_name"].upper()}, truth)["supplier"]
    assert not check_document(row | {"supplier": first_word[:-1] + "x"}, truth)["supplier"]
    assert not check_document(row, truth)["supplier"]
