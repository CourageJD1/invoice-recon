"""Scores a filled-in manual timing workbook against the batch's answer key.

The same measures will score the tool later, so both runs are judged alike:
time per document, data-entry accuracy, payment matching, problems caught and
false alarms.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openpyxl import load_workbook

from recon import flags

from .layout import (
    CHECKPOINTS,
    DEFAULT_MONTHLY_VOLUME,
    FIRST_DATA_ROW,
    INVOICE_COLUMNS,
    INVOICE_SHEET,
    PAYMENT_COLUMNS,
    PAYMENT_SHEET,
    PHASE_ENDS,
    START_SHEET,
    VOLUME_LABEL,
)

CASE_FLAG = {
    "amount_mismatch": flags.AMOUNT_MISMATCH,
    "missing_payment": flags.MISSING_PAYMENT,
    "duplicate_invoice": flags.DUPLICATE_INVOICE,
    "suspected_duplicate": flags.SUSPECTED_DUPLICATE,
    "unmatched_payment": flags.UNMATCHED_PAYMENT,
    "duplicate_payment": flags.DUPLICATE_PAYMENT,
}
CHECKED_FIELDS = ("supplier", "type", "number", "issue_date", "due_date", "currency",
                  "net", "tax", "total", "po_number")
LEGAL_SUFFIXES = {"ltd", "limited", "llp", "plc", "gmbh", "sarl", "bv", "srl", "inc", "llc", "and"}
NOTHING = {"", "NONE", "-", "N/A", "NA"}


# ----- reading what was typed -----------------------------------------------------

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


def entered_flag(value) -> str | None:
    flag = code(value)
    return None if flag in ("", "OK") else flag


def split_numbers(value) -> set[str]:
    raw = text(value)
    if code(raw) in NOTHING:
        return set()
    parts = re.split(r"[,;\n]|\s\+\s|\s&\s|\band\b", raw)
    return {code(part) for part in parts if code(part)}


def _read_table(ws, columns: tuple) -> dict[str, dict]:
    rows = {}
    for r in range(FIRST_DATA_ROW, ws.max_row + 1):
        ident = text(ws.cell(r, 1).value)
        if ident:
            rows[ident] = {key: ws.cell(r, c).value for c, (key, *_rest) in enumerate(columns, 1)}
    return rows


def _number(value) -> float:
    try:
        return float(value) if value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _read_timing(ws) -> tuple[dict[str, float | None], float]:
    readings: dict[str, float | None] = {}
    volume = float(DEFAULT_MONTHLY_VOLUME)
    for r in range(1, ws.max_row + 1):
        label = text(ws.cell(r, 1).value)
        if label in CHECKPOINTS:
            parts = [ws.cell(r, c).value for c in (2, 3, 4)]
            if all(p in (None, "") for p in parts):
                readings[label] = None
            else:
                hours, minutes, seconds = (_number(p) for p in parts)
                readings[label] = hours * 60 + minutes + seconds / 60
        elif label == VOLUME_LABEL and _number(ws.cell(r, 2).value) > 0:
            volume = _number(ws.cell(r, 2).value)
    return readings, volume


# ----- checking against the answer key -------------------------------------------

def _amount_ok(value, expected: str, *, blank_is_zero: bool = False) -> bool:
    got = parse_amount(value)
    if got is None and blank_is_zero and text(value) == "":
        got = Decimal("0.00")
    return got is not None and got == Decimal(expected)


def check_document(row: dict, truth: dict) -> dict[str, bool]:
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


def check_payment(row: dict, truth: dict) -> bool:
    typed = split_numbers(row["invoices"])
    required = {code(m["number"]) for m in truth["expected_matches"] if m["doc_type"] == "invoice"}
    optional = {code(m["number"]) for m in truth["expected_matches"] if m["doc_type"] != "invoice"}
    return required <= typed <= required | optional


def _minutes(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def score_workbook(path: Path, key: dict) -> dict:
    wb = load_workbook(path)   # typed values only; the sheet's own formulas are not trusted
    documents = _read_table(wb[INVOICE_SHEET], INVOICE_COLUMNS)
    payments = _read_table(wb[PAYMENT_SHEET], PAYMENT_COLUMNS)
    readings, volume = _read_timing(wb[START_SHEET])
    blank_doc = {k: None for k, *_ in INVOICE_COLUMNS}
    blank_payment = {k: None for k, *_ in PAYMENT_COLUMNS}

    # Data entry
    field_right = dict.fromkeys(CHECKED_FIELDS, 0)
    entry_errors = []
    docs_all_right = 0
    for name, truth in key["documents"].items():
        checks = check_document(documents.get(name, blank_doc), truth)
        for field, ok in checks.items():
            field_right[field] += ok
        wrong = [f for f, ok in checks.items() if not ok]
        if wrong:
            entry_errors.append({"document": name, "fields": wrong})
        else:
            docs_all_right += 1
    n_docs = len(key["documents"])
    n_checks = n_docs * len(CHECKED_FIELDS)

    # Payment matching
    wrong_matches = [pid for pid, truth in key["payments"].items()
                     if not check_payment(payments.get(pid, blank_payment), truth)]

    # Flags
    typed_flags = {name: entered_flag(row["flag"]) for name, row in documents.items()}
    typed_flags |= {pid: entered_flag(row["flag"]) for pid, row in payments.items()}
    expected_flags = {name: set(d["expected_flags"]) for name, d in key["documents"].items()}
    expected_flags |= {pid: set(p["expected_flags"]) for pid, p in key["payments"].items()}

    by_kind: dict[str, dict[str, int]] = {}
    missed = []
    for case in key["cases"]:
        if not case["problem"]:
            continue
        flag = CASE_FLAG[case["kind"]]
        items = case["documents"] + case["payments"]
        caught = any(typed_flags.get(item) == flag for item in items)
        tally = by_kind.setdefault(case["kind"], {"caught": 0, "total": 0})
        tally["total"] += 1
        tally["caught"] += caught
        if not caught:
            missed.append({"kind": case["kind"], "items": items, "note": case["note"]})
    false_alarms = [
        {"item": item, "flag": flag}
        for item, flag in sorted(typed_flags.items())
        if flag is not None and flag not in expected_flags.get(item, set())
    ]

    # Time
    p1, p2, p3 = (readings.get(label) for label in PHASE_ENDS)
    total = p3
    per_doc = None if total is None else total / n_docs
    problems_total = sum(t["total"] for t in by_kind.values())
    problems_caught = sum(t["caught"] for t in by_kind.values())

    return {
        "batch": key["batch"],
        "time": {
            "checkpoints_min": {label: _minutes(readings.get(label)) for label in CHECKPOINTS},
            "phase_1_keying_min": _minutes(p1),
            "phase_2_matching_min": _minutes(None if p1 is None or p2 is None else p2 - p1),
            "phase_3_flagging_min": _minutes(None if p2 is None or p3 is None else p3 - p2),
            "total_min": _minutes(total),
            "minutes_per_document": _minutes(per_doc),
            "monthly_volume": volume,
            "hours_per_month": _minutes(None if per_doc is None else per_doc * volume / 60),
        },
        "data_entry": {
            "documents": n_docs,
            "documents_all_correct": docs_all_right,
            "field_accuracy": round(sum(field_right.values()) / n_checks, 4),
            "fields_correct": field_right,
            "errors": entry_errors,
        },
        "matching": {
            "payments": len(key["payments"]),
            "correct": len(key["payments"]) - len(wrong_matches),
            "wrong": wrong_matches,
        },
        "problems": {
            "total": problems_total,
            "caught": problems_caught,
            "by_kind": by_kind,
            "missed": missed,
        },
        "false_alarms": false_alarms,
    }


def format_report(result: dict) -> str:
    t, d, m, p = result["time"], result["data_entry"], result["matching"], result["problems"]
    lines = [f"Manual run, batch {result['batch']}", ""]
    if t["total_min"] is None:
        lines.append("Time: no final stopwatch reading found on the Start here tab")
    else:
        lines += [
            f"Time: {t['total_min']:.1f} min in total, {t['minutes_per_document']:.2f} min per document",
            f"  keying {t['phase_1_keying_min']} min, matching {t['phase_2_matching_min']} min, "
            f"flagging {t['phase_3_flagging_min']} min",
            f"  at {t['monthly_volume']:,.0f} documents a month: {t['hours_per_month']:.1f} hours",
        ]
    lines += [
        "",
        f"Data entry: {d['documents_all_correct']}/{d['documents']} documents fully right, "
        f"{d['field_accuracy']:.1%} of fields right",
        "  " + ", ".join(f"{field} {n}/{d['documents']}" for field, n in d["fields_correct"].items()),
        f"Payment matching: {m['correct']}/{m['payments']} payments linked to the right invoices",
        f"Problems caught: {p['caught']}/{p['total']}",
    ]
    for kind, tally in sorted(p["by_kind"].items()):
        lines.append(f"  {kind}: {tally['caught']}/{tally['total']}")
    lines.append(f"False alarms: {len(result['false_alarms'])}")
    for alarm in result["false_alarms"]:
        lines.append(f"  {alarm['item']}: {alarm['flag']}")
    if p["missed"]:
        lines.append("Missed:")
        for miss in p["missed"]:
            lines.append(f"  {miss['kind']} ({', '.join(miss['items'])}): {miss['note']}")
    return "\n".join(lines)
