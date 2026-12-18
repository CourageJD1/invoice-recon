"""Scores a filled-in manual timing workbook against the batch's answer key.

The same measures will score the tool later, so both runs are judged alike:
time per document, data-entry accuracy, payment matching, problems caught and
false alarms.
"""

from __future__ import annotations

import re
from pathlib import Path

from openpyxl import load_workbook

from recon import flags
from recon.fieldcheck import CHECKED_FIELDS, check_document, code, text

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
NOTHING = {"", "NONE", "-", "N/A", "NA"}


# ----- reading what was typed -----------------------------------------------------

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
