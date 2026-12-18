"""Measures a reader's accuracy against a batch's answer key.

Fields are graded with the same rules as the manual run (``recon.fieldcheck``).
The number that matters most is "wrong but not sent for review": those are the
errors nobody would catch.
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path

from recon.fieldcheck import CHECKED_FIELDS, check_document

from .pipeline import ExtractionCache, Reader, read_document


def load_answer_key(batch_dir: Path, *, allow_sealed: bool = False) -> dict:
    batch_dir = Path(batch_dir)
    manifest = json.loads((batch_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("answer_key_sealed") and not allow_sealed:
        raise PermissionError(
            f"Batch {manifest['batch']}'s answer key is sealed. Only evaluate on it after the manual "
            "timing run has been scored (then pass --allow-sealed)."
        )
    return json.loads((batch_dir / manifest["answer_key"]).read_text(encoding="utf-8"))


def _summary(docs: list[dict]) -> dict:
    n = len(docs)
    fields_right = sum(len(CHECKED_FIELDS) - len(d["wrong_fields"]) for d in docs)
    return {
        "documents": n,
        "all_fields_right": sum(not d["wrong_fields"] for d in docs),
        "field_accuracy": round(fields_right / (n * len(CHECKED_FIELDS)), 4) if n else None,
    }


def evaluate(reader: Reader, batch_dir: Path, *, cache: ExtractionCache | None = None,
             allow_sealed: bool = False) -> dict:
    batch_dir = Path(batch_dir)
    key = load_answer_key(batch_dir, allow_sealed=allow_sealed)
    started = time.perf_counter()
    docs = []
    for name, truth in key["documents"].items():
        extraction = read_document((batch_dir / "invoices" / name).read_bytes(), name, reader, cache)
        checks = check_document(extraction.as_row(), truth)
        docs.append({
            "file": name,
            "layout": truth["layout"],
            "scanned": truth["scanned"],
            "status": extraction.status,
            "problems": extraction.problems,
            "wrong_fields": [field for field, ok in checks.items() if not ok],
            "usage": None if extraction.from_cache else extraction.usage,
            "from_cache": extraction.from_cache,
        })
    seconds = time.perf_counter() - started

    by_layout = defaultdict(list)
    for d in docs:
        by_layout[d["layout"]].append(d)
    field_right = {f: sum(f not in d["wrong_fields"] for d in docs) for f in CHECKED_FIELDS}
    review = [d for d in docs if d["status"] == "needs_review"]
    return {
        "batch": key["batch"],
        "reader": reader.name,
        "seconds": round(seconds, 2),
        "overall": _summary(docs),
        "by_kind": {
            "text": _summary([d for d in docs if not d["scanned"]]),
            "scanned": _summary([d for d in docs if d["scanned"]]),
        },
        "by_layout": {layout: _summary(group) for layout, group in sorted(by_layout.items())},
        "fields_right": field_right,
        "sent_for_review": {
            "documents": len(review),
            "with_errors": sum(bool(d["wrong_fields"]) for d in review),
        },
        "silent_errors": [d["file"] for d in docs if d["wrong_fields"] and d["status"] == "ok"],
        "tokens": {
            "documents_sent": sum(d["usage"] is not None for d in docs),
            "from_cache": sum(d["from_cache"] for d in docs),
            "input": sum(d["usage"]["input_tokens"] for d in docs if d["usage"]),
            "output": sum(d["usage"]["output_tokens"] for d in docs if d["usage"]),
        },
        "documents": docs,
    }


def _line(label: str, s: dict) -> str:
    if not s["documents"]:
        return f"  {label}: none"
    return (f"  {label}: {s['all_fields_right']}/{s['documents']} documents fully right, "
            f"{s['field_accuracy']:.1%} of fields")


def format_report(result: dict) -> str:
    o, review, tokens = result["overall"], result["sent_for_review"], result["tokens"]
    lines = [
        f"Extraction with the {result['reader']} reader on batch {result['batch']} "
        f"({o['documents']} documents, {result['seconds']:.1f} s)",
        f"All fields right: {o['all_fields_right']}/{o['documents']} documents, {o['field_accuracy']:.1%} of fields",
        _line("Text PDFs", result["by_kind"]["text"]),
        _line("Scanned PDFs", result["by_kind"]["scanned"]),
        "By layout: " + ", ".join(f"{layout} {s['all_fields_right']}/{s['documents']}"
                                  for layout, s in result["by_layout"].items()),
        "By field: " + ", ".join(f"{field} {n}/{o['documents']}" for field, n in result["fields_right"].items()),
        f"Sent for review: {review['documents']} ({review['with_errors']} had errors, "
        f"{review['documents'] - review['with_errors']} were fine)",
        f"Wrong but not sent for review: {len(result['silent_errors'])}"
        + (f" ({', '.join(result['silent_errors'])})" if result["silent_errors"] else ""),
    ]
    if tokens["documents_sent"] or tokens["from_cache"]:
        lines.append(f"API: {tokens['documents_sent']} documents sent, {tokens['from_cache']} from cache, "
                     f"{tokens['input']:,} input and {tokens['output']:,} output tokens")
    return "\n".join(lines)
