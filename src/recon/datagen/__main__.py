"""Command line: python -m recon.datagen --batch A"""

from __future__ import annotations

import argparse
import secrets
from datetime import date
from pathlib import Path

from .scenario import generate_batch
from .writer import write_batch

# Batch A is for building and testing the tool. Batch B is held back for the
# timing benchmark: its seed is random and its answer key is sealed.
DEFAULTS = {
    "A": {"seed": 1001, "as_of": date(2026, 10, 31), "seal": False},
    "B": {"seed": None, "as_of": date(2026, 12, 15), "seal": True},
}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m recon.datagen",
        description="Generate synthetic supplier invoices (PDF), a bank payments CSV and an answer key.",
    )
    parser.add_argument("--batch", required=True, help="batch name: A (development) or B (held out for timing)")
    parser.add_argument("--seed", type=int, help="random seed (default: 1001 for A, random for other batches)")
    parser.add_argument("--as-of", type=date.fromisoformat, help="statement date, YYYY-MM-DD")
    parser.add_argument("--documents", type=int, default=50, help="number of documents (default 50)")
    parser.add_argument("--out", type=Path, default=Path("data"), help="output folder (default ./data)")
    parser.add_argument("--seal", action=argparse.BooleanOptionalAction, default=None,
                        help="put the answer key in a _sealed folder (default: on for every batch except A)")
    parser.add_argument("--force", action="store_true", help="replace an existing batch folder")
    args = parser.parse_args(argv)

    name = args.batch.upper()
    defaults = DEFAULTS.get(name, {"seed": None, "as_of": date.today(), "seal": True})
    seed = args.seed if args.seed is not None else defaults["seed"]
    if seed is None:
        seed = secrets.randbelow(1_000_000_000)
    as_of = args.as_of or defaults["as_of"]
    seal = defaults["seal"] if args.seal is None else args.seal

    batch = generate_batch(name, seed=seed, as_of=as_of, n_documents=args.documents)
    batch_dir = write_batch(batch, args.out, seal_answer_key=seal, force=args.force)

    print(f"Batch {name}: {len(batch.documents)} documents and {len(batch.payments)} payments "
          f"written to {batch_dir}")
    if seal:
        print(f"The answer key is sealed in {batch_dir / '_sealed'}. "
              "Don't open it until the manual timing run is finished.")
    else:
        summary = batch.answer_key()["summary"]["cases"]
        print("Cases: " + ", ".join(f"{kind} {count}" for kind, count in summary.items()))


if __name__ == "__main__":
    main()
