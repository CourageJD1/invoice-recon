"""Command line for the manual timing benchmark.

    python -m recon.benchmark sheet --batch B   # make the workbook to fill in
    python -m recon.benchmark score --batch B   # score it once the run is finished
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .layout import SCORE_NAME, WORKBOOK_NAME
from .score import format_report, score_workbook
from .workbook import build_workbook


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m recon.benchmark",
                                     description="Manual timing benchmark: make the workbook, then score it.")
    commands = parser.add_subparsers(dest="command", required=True)

    sheet = commands.add_parser("sheet", help="create the workbook for a manual run")
    sheet.add_argument("--batch", required=True, help="batch name, e.g. B")
    sheet.add_argument("--data", type=Path, default=Path("data"), help="data folder (default ./data)")
    sheet.add_argument("--force", action="store_true", help="replace an existing workbook")

    score = commands.add_parser("score", help="score a finished workbook against the answer key")
    score.add_argument("--batch", required=True, help="batch name, e.g. B")
    score.add_argument("--data", type=Path, default=Path("data"), help="data folder (default ./data)")
    score.add_argument("--sheet", type=Path, help=f"workbook to score (default: the batch's {WORKBOOK_NAME})")

    args = parser.parse_args(argv)
    batch_dir = args.data / f"batch_{args.batch.upper()}"
    if not batch_dir.is_dir():
        parser.error(f"{batch_dir} not found. Generate it first: python -m recon.datagen --batch {args.batch}")

    if args.command == "sheet":
        path = build_workbook(batch_dir, force=args.force)
        print(f"Workbook ready: {path}")
        print("Read benchmark/METHOD.md before you open it.")
        return

    manifest = json.loads((batch_dir / "manifest.json").read_text(encoding="utf-8"))
    key = json.loads((batch_dir / manifest["answer_key"]).read_text(encoding="utf-8"))
    result = score_workbook(args.sheet or batch_dir / WORKBOOK_NAME, key)
    out = batch_dir / SCORE_NAME
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(format_report(result))
    print(f"\nSaved to {out}")


if __name__ == "__main__":
    main()
