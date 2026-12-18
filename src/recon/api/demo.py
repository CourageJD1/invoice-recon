"""Loads the demo batch into an empty database, so a fresh deployment has something to show.

The demo is always batch A's content (fixed seed 1001): fifty synthetic PDFs are
generated in a temporary folder, read with the free rules reader, stored and
matched, exactly as `python -m recon.match run --batch A` does locally. The
held-out batch B is never used here.
"""

from __future__ import annotations

import logging
import tempfile
from datetime import date
from pathlib import Path

from recon.db import store

log = logging.getLogger("uvicorn.error.recon")   # shows in uvicorn's (and Render's) log

DEMO_SEED = 1001
DEMO_AS_OF = date(2026, 10, 31)


def ensure_demo_batch(conn, name: str) -> bool:
    """Create, read and match the demo batch if the database doesn't have it. True if it was created."""
    if store.find_batch(conn, name) is not None:
        return False
    from recon.datagen.scenario import generate_batch
    from recon.datagen.writer import write_batch
    from recon.extract.rules import RulesReader
    from recon.match.evaluate import read_batch
    from recon.match.payments import read_payments

    log.info("Loading demo batch %s", name)
    with tempfile.TemporaryDirectory() as folder:
        batch = generate_batch(name, seed=DEMO_SEED, as_of=DEMO_AS_OF)
        batch_dir = write_batch(batch, Path(folder), seal_answer_key=False)
        read = read_batch(batch_dir, RulesReader())
        payments = read_payments(batch_dir)
    batch_id = store.save_batch(conn, name, DEMO_AS_OF)
    store.save_documents(conn, batch_id, read)
    store.save_payments(conn, batch_id, payments)
    store.match_batch(conn, batch_id, DEMO_AS_OF)
    log.info("Demo batch %s loaded: %d documents, %d payments", name, len(read), len(payments))
    return True
