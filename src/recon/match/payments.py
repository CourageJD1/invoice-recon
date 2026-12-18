"""Reading a bank payments export (CSV), with checks that give clear errors."""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path

REQUIRED_COLUMNS = ("payment_id", "payment_date", "payee", "amount", "currency")


def parse_payments_csv(text: str) -> list[dict[str, str]]:
    """Rows of a payments CSV, after checking the columns, dates and amounts can be read."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"The payments file is missing these columns: {', '.join(missing)}")
    rows = list(reader)
    for line, row in enumerate(rows, start=2):
        try:
            date.fromisoformat(row["payment_date"])
        except ValueError:
            raise ValueError(
                f"payments.csv line {line}: the date {row['payment_date']!r} isn't written as YYYY-MM-DD. "
                "If the file was opened and saved in Excel, Excel rewrites dates in the computer's own "
                "format. Generate the batch again or restore the original file."
            ) from None
        try:
            Decimal(row["amount"])
        except ArithmeticError:
            raise ValueError(f"payments.csv line {line}: the amount {row['amount']!r} isn't a number") from None
    return rows


def read_payments(batch_dir: Path) -> list[dict[str, str]]:
    return parse_payments_csv((Path(batch_dir) / "payments.csv").read_text(encoding="utf-8-sig"))
