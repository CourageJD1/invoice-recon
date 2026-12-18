"""Command line for matching.

    python -m recon.match eval --batch A      # read, match and grade in memory (no database)
    python -m recon.match run --batch A       # read the PDFs, store everything in PostgreSQL, match
    python -m recon.match rematch --batch A   # match what's stored again (the daily job)
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from recon.extract.__main__ import CACHE_DIR, _reader
from recon.extract.pipeline import ExtractionCache

from .evaluate import batch_as_of, evaluate_batch, format_report, read_batch, read_payments


def _sealed(batch_dir: Path) -> bool:
    manifest = batch_dir / "manifest.json"
    return manifest.exists() and json.loads(manifest.read_text(encoding="utf-8")).get("answer_key_sealed", False)


def _print_summary(name: str, run_id: int, as_of: date, counts: dict) -> None:
    def joined(d: dict) -> str:
        return ", ".join(f"{k} {v}" for k, v in d.items()) or "none"

    print(f"Batch {name}: matching run {run_id}, statement date {as_of.isoformat()}")
    print(f"  Documents: {joined(counts['documents'])}")
    print(f"  Payments: {joined(counts['payments'])}")
    print(f"  Flags: {joined(counts['flags'])}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m recon.match",
                                     description="Match payments to invoices and flag problems.")
    commands = parser.add_subparsers(dest="command", required=True)
    helps = {
        "eval": "read, match and grade a batch in memory against its answer key",
        "run": "read a batch's PDFs and payments into PostgreSQL and match them",
        "rematch": "match what's already stored for a batch again",
    }
    for name, text in helps.items():
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--batch", required=True, help="batch name, e.g. A")
        sub.add_argument("--data", type=Path, default=Path("data"), help="data folder (default ./data)")
        sub.add_argument("--allow-sealed", action="store_true",
                         help="allow a batch whose answer key is sealed (only after its manual run)")
        if name != "rematch":
            sub.add_argument("--reader", choices=("rules", "claude"), default="rules")
            sub.add_argument("--model", help="Claude model (default: RECON_CLAUDE_MODEL or claude-haiku-5-5)")
            sub.add_argument("--yes", action="store_true", help="confirm sending PDFs to the Claude API")
        if name != "eval":
            sub.add_argument("--as-of", type=date.fromisoformat,
                             help="statement date, YYYY-MM-DD (default: the batch's own)")
    args = parser.parse_args(argv)

    name = args.batch.upper()
    batch_dir = args.data / f"batch_{name}"
    if _sealed(batch_dir) and not args.allow_sealed:
        parser.error(f"Batch {name}'s answer key is sealed, and matching it would show its problems. "
                     "Only do this after the manual timing run has been scored (then pass --allow-sealed).")

    if args.command == "rematch":
        from recon.db import connect, migrate
        from recon.db.store import find_batch, match_batch, summary

        with connect() as conn:
            migrate(conn)
            found = find_batch(conn, name)
            if found is None:
                parser.error(f"Batch {name} isn't in the database yet. Load it first: python -m recon.match run --batch {name}")
            batch_id, stored_as_of = found
            as_of = args.as_of or stored_as_of
            run_id, _ = match_batch(conn, batch_id, as_of)
            _print_summary(name, run_id, as_of, summary(conn, name))
        return

    if not batch_dir.is_dir():
        parser.error(f"{batch_dir} not found")
    reader = _reader(args.reader, args.model)
    if args.reader == "claude" and not args.yes:
        print(f"This sends up to {len(list((batch_dir / 'invoices').glob('*.pdf')))} PDFs to the Claude API with "
              f"{reader.model}, which costs money. PDFs already in the cache aren't sent again. Add --yes to go ahead.")
        return
    cache = ExtractionCache(CACHE_DIR) if args.reader == "claude" else None

    try:
        payment_rows = read_payments(batch_dir)
    except ValueError as err:
        parser.error(str(err))

    if args.command == "eval":
        result = evaluate_batch(batch_dir, reader, cache=cache, allow_sealed=args.allow_sealed)
        out = batch_dir / f"reconciliation_{reader.name.replace(':', '-')}.json"
        out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
        print(format_report(result))
        print(f"\nSaved to {out}")
        return

    from recon.db import connect, migrate
    from recon.db.store import match_batch, save_batch, save_documents, save_payments, summary

    as_of = args.as_of or batch_as_of(batch_dir)
    read = read_batch(batch_dir, reader, cache)
    with connect() as conn:
        migrate(conn)
        batch_id = save_batch(conn, name, as_of)
        save_documents(conn, batch_id, read)
        save_payments(conn, batch_id, payment_rows)
        run_id, _ = match_batch(conn, batch_id, as_of)
        review = sum(e.status != "ok" for e, _ in read)
        print(f"Read {len(read)} documents with the {reader.name} reader ({review} need review) "
              f"and {len(payment_rows)} payments.")
        _print_summary(name, run_id, as_of, summary(conn, name))


if __name__ == "__main__":
    main()
