"""Command line for invoice extraction.

    python -m recon.extract read data/batch_A/invoices/doc_001.pdf
    python -m recon.extract eval --batch A
    python -m recon.extract eval --batch A --reader claude --yes   # sends PDFs to the Claude API
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .evaluate import evaluate, format_report, load_answer_key
from .pipeline import ExtractionCache, read_document
from .rules import RulesReader

CACHE_DIR = Path("data") / "cache"


def _reader(name: str, model: str | None):
    if name == "rules":
        return RulesReader()
    from .claude import ClaudeReader

    return ClaudeReader(model=model)


def _claude_errors():
    import anthropic

    return {
        anthropic.AuthenticationError: "No working Claude API credentials. Sign in with `ant auth login` "
                                       "or set ANTHROPIC_API_KEY.",
        anthropic.PermissionDeniedError: "These Claude API credentials can't use this model.",
        anthropic.NotFoundError: "Model not found. Check RECON_CLAUDE_MODEL or --model.",
        anthropic.BadRequestError: "The Claude API rejected the request",
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m recon.extract",
                                     description="Read invoice fields from supplier PDFs.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("read", "read one PDF and print its fields"),
                       ("eval", "measure accuracy on a batch against its answer key")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--reader", choices=("rules", "claude"), default="rules",
                         help="rules (free, text PDFs only) or claude (API, reads scans too)")
        sub.add_argument("--model", help="Claude model (default: RECON_CLAUDE_MODEL or claude-haiku-5-5)")
        sub.add_argument("--yes", action="store_true", help="confirm sending PDFs to the Claude API")
        if name == "read":
            sub.add_argument("pdf", type=Path)
        else:
            sub.add_argument("--batch", required=True, help="batch name, e.g. A")
            sub.add_argument("--data", type=Path, default=Path("data"), help="data folder (default ./data)")
            sub.add_argument("--allow-sealed", action="store_true",
                             help="allow a batch whose answer key is sealed (only after its manual run)")
    args = parser.parse_args(argv)

    reader = _reader(args.reader, args.model)
    cache = ExtractionCache(CACHE_DIR) if args.reader == "claude" else None

    if args.command == "eval":
        batch_dir = args.data / f"batch_{args.batch.upper()}"
        if not batch_dir.is_dir():
            parser.error(f"{batch_dir} not found")
        try:
            key = load_answer_key(batch_dir, allow_sealed=args.allow_sealed)
        except PermissionError as err:
            parser.error(str(err))
        count = len(key["documents"])
    else:
        count = 1

    if args.reader == "claude" and not args.yes:
        print(f"This sends up to {count} PDF(s) to the Claude API with {reader.model}, which costs money. "
              "PDFs already in the cache aren't sent again. Add --yes to go ahead.")
        return

    try:
        if args.command == "read":
            extraction = read_document(args.pdf.read_bytes(), args.pdf.name, reader, cache)
            print(json.dumps(extraction.to_dict(), indent=2))
            return
        result = evaluate(reader, batch_dir, cache=cache, allow_sealed=args.allow_sealed)
    except Exception as err:
        if args.reader == "claude":
            for kind, message in _claude_errors().items():
                if isinstance(err, kind):
                    raise SystemExit(f"{message}: {err}" if kind.__name__ == "BadRequestError" else message)
        raise

    slug = reader.name.replace(":", "-")
    out = batch_dir / f"extraction_{slug}.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(format_report(result))
    print(f"\nSaved to {out}")


if __name__ == "__main__":
    main()
