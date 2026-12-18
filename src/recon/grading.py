"""Grades a reconciliation, done by hand or by the tool, against a batch's answer key.

Both the manual workbook and the tool's output are turned into the same rows and
graded here, so the two are judged by exactly the same rules.

Document rows (keyed by file name): supplier, type, number, issue_date, due_date,
currency, net, tax, total, po_number, flag.
Payment rows (keyed by payment ID): invoices (numbers, comma separated), flag.
"""

from __future__ import annotations

import re

from recon import flags
from recon.fieldcheck import CHECKED_FIELDS, check_document, code, text

CASE_FLAG = {
    "amount_mismatch": flags.AMOUNT_MISMATCH,
    "missing_payment": flags.MISSING_PAYMENT,
    "duplicate_invoice": flags.DUPLICATE_INVOICE,
    "suspected_duplicate": flags.SUSPECTED_DUPLICATE,
    "unmatched_payment": flags.UNMATCHED_PAYMENT,
    "duplicate_payment": flags.DUPLICATE_PAYMENT,
}
NOTHING = {"", "NONE", "-", "N/A", "NA"}
BLANK_DOCUMENT = dict.fromkeys(("supplier", "type", "number", "issue_date", "due_date", "currency",
                                "net", "tax", "total", "po_number", "flag"))
BLANK_PAYMENT = {"invoices": None, "flag": None}


def entered_flag(value) -> str | None:
    flag = code(value)
    return None if flag in ("", "OK") else flag


def split_numbers(value) -> set[str]:
    raw = text(value)
    if code(raw) in NOTHING:
        return set()
    parts = re.split(r"[,;\n]|\s\+\s|\s&\s|\band\b", raw)
    return {code(part) for part in parts if code(part)}


def check_payment(row: dict, truth: dict) -> bool:
    """Right if every expected invoice is named and nothing else is (a credit note may be named or not)."""
    typed = split_numbers(row["invoices"])
    required = {code(m["number"]) for m in truth["expected_matches"] if m["doc_type"] == "invoice"}
    optional = {code(m["number"]) for m in truth["expected_matches"] if m["doc_type"] != "invoice"}
    return required <= typed <= required | optional


def grade(documents: dict[str, dict], payments: dict[str, dict], key: dict) -> dict:
    # Data entry
    field_right = dict.fromkeys(CHECKED_FIELDS, 0)
    entry_errors = []
    docs_all_right = 0
    for name, truth in key["documents"].items():
        checks = check_document(documents.get(name, BLANK_DOCUMENT), truth)
        for field, ok in checks.items():
            field_right[field] += ok
        wrong = [f for f, ok in checks.items() if not ok]
        if wrong:
            entry_errors.append({"document": name, "fields": wrong})
        else:
            docs_all_right += 1
    n_docs = len(key["documents"])

    # Payment matching
    wrong_matches = [pid for pid, truth in key["payments"].items()
                     if not check_payment(payments.get(pid, BLANK_PAYMENT), truth)]

    # Flags: a problem counts as caught when any document or payment in it has the right flag
    typed_flags = {name: entered_flag(row.get("flag")) for name, row in documents.items()}
    typed_flags |= {pid: entered_flag(row.get("flag")) for pid, row in payments.items()}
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

    return {
        "batch": key["batch"],
        "data_entry": {
            "documents": n_docs,
            "documents_all_correct": docs_all_right,
            "field_accuracy": round(sum(field_right.values()) / (n_docs * len(CHECKED_FIELDS)), 4),
            "fields_correct": field_right,
            "errors": entry_errors,
        },
        "matching": {
            "payments": len(key["payments"]),
            "correct": len(key["payments"]) - len(wrong_matches),
            "wrong": wrong_matches,
        },
        "problems": {
            "total": sum(t["total"] for t in by_kind.values()),
            "caught": sum(t["caught"] for t in by_kind.values()),
            "by_kind": by_kind,
            "missed": missed,
        },
        "false_alarms": false_alarms,
    }


def report_lines(result: dict) -> list[str]:
    d, m, p = result["data_entry"], result["matching"], result["problems"]
    lines = [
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
    return lines
