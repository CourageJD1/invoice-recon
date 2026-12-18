"""Writes a generated batch to disk: invoice PDFs, payments CSV, answer key, manifest."""

from __future__ import annotations

import csv
import json
import random
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .render import render_pdf, to_scanned
from .scenario import GENERATOR_VERSION, PAYMENT_CSV_COLUMNS, Batch

SEALED_DIR = "_sealed"
SEALED_README = """\
Don't open answer_key.json until you have finished the manual timing run.

It lists every planted problem in this batch. Looking first would make the
manual benchmark worthless.
"""


def write_batch(batch: Batch, out_root: Path, *, seal_answer_key: bool, force: bool = False) -> Path:
    batch_dir = Path(out_root) / f"batch_{batch.name}"
    if batch_dir.exists() and any(batch_dir.iterdir()):
        if not force:
            raise FileExistsError(
                f"{batch_dir} already exists. Pass --force to replace it "
                "(don't do that to a batch you've already timed)."
            )
        shutil.rmtree(batch_dir)

    invoice_dir = batch_dir / "invoices"
    invoice_dir.mkdir(parents=True)
    scan_rng = random.Random(batch.seed ^ 0x5CA9)   # own stream: rendering never changes the scenario
    for doc in sorted(batch.documents, key=lambda d: d.filename):
        pdf = render_pdf(doc)
        if doc.scanned:
            pdf = to_scanned(pdf, scan_rng)
        (invoice_dir / doc.filename).write_bytes(pdf)

    with open(batch_dir / "payments.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=PAYMENT_CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(batch.payment_rows())

    key_dir = batch_dir / SEALED_DIR if seal_answer_key else batch_dir
    key_dir.mkdir(exist_ok=True)
    key_path = key_dir / "answer_key.json"
    key_path.write_text(json.dumps(batch.answer_key(), indent=2, ensure_ascii=False), encoding="utf-8")
    if seal_answer_key:
        (key_dir / "README.txt").write_text(SEALED_README, encoding="utf-8")

    manifest = {
        "batch": batch.name,
        "as_of": batch.as_of.isoformat(),
        "documents": len(batch.documents),
        "payments": len(batch.payments),
        "answer_key": key_path.relative_to(batch_dir).as_posix(),
        "answer_key_sealed": seal_answer_key,
        "generator_version": GENERATOR_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (batch_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return batch_dir
