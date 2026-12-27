"""Scores a filled-in manual timing workbook against the batch's answer key.

The workbook's entries go through ``recon.grading``, the same grading the tool's
output gets, so both runs are judged alike. This module adds the timing.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from recon.fieldcheck import text
from recon.grading import grade, report_lines

from .layout import (
    CHECKPOINTS,
    DEFAULT_MONTHLY_VOLUME,
    EXAMPLE_LABEL,
    EXAMPLE_ROW,
    INVOICE_COLUMNS,
    INVOICE_SHEET,
    PAYMENT_COLUMNS,
    PAYMENT_SHEET,
    PHASE_ENDS,
    START_SHEET,
    VOLUME_LABEL,
)


def _read_table(ws, columns: tuple) -> dict[str, dict]:
    """Rows by file name or payment ID. The example row is skipped by its label, not its position,
    because sorting the tab in Excel moves it."""
    rows = {}
    for r in range(EXAMPLE_ROW, ws.max_row + 1):
        ident = text(ws.cell(r, 1).value)
        if ident and ident != EXAMPLE_LABEL:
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


def _minutes(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def score_workbook(path: Path, key: dict) -> dict:
    wb = load_workbook(path)   # typed values only; the sheet's own formulas are not trusted
    documents = _read_table(wb[INVOICE_SHEET], INVOICE_COLUMNS)
    payments = _read_table(wb[PAYMENT_SHEET], PAYMENT_COLUMNS)
    readings, volume = _read_timing(wb[START_SHEET])
    graded = grade(documents, payments, key)

    p1, p2, p3 = (readings.get(label) for label in PHASE_ENDS)
    per_doc = None if p3 is None else p3 / len(key["documents"])
    return {
        "batch": key["batch"],
        "time": {
            "checkpoints_min": {label: _minutes(readings.get(label)) for label in CHECKPOINTS},
            "phase_1_keying_min": _minutes(p1),
            "phase_2_matching_min": _minutes(None if p1 is None or p2 is None else p2 - p1),
            "phase_3_flagging_min": _minutes(None if p2 is None or p3 is None else p3 - p2),
            "total_min": _minutes(p3),
            "minutes_per_document": _minutes(per_doc),
            "monthly_volume": volume,
            "hours_per_month": _minutes(None if per_doc is None else per_doc * volume / 60),
        },
        "data_entry": graded["data_entry"],
        "matching": graded["matching"],
        "problems": graded["problems"],
        "false_alarms": graded["false_alarms"],
    }


def format_report(result: dict) -> str:
    t = result["time"]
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
    return "\n".join(lines + [""] + report_lines(result))
