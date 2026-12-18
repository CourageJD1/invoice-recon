# Invoice and payment reconciliation

[![Tests](https://github.com/CourageJD1/invoice-recon/actions/workflows/tests.yml/badge.svg)](https://github.com/CourageJD1/invoice-recon/actions/workflows/tests.yml)

**Status:** 6 of 7 stages done. The tool is live and matches every day. Still to come: timing 50
invoices by hand against the tool (the hours-saved figure) and the Power BI report. See
[Status](#status) and [Results](#results).

A tool that reads supplier invoices (PDF), matches them to a bank payments export (CSV) and flags
problems: wrong amounts, missing payments, duplicate invoices and duplicate payments. The headline
measurement is time saved: matching 50 invoices by hand versus with the tool.

**Live demo:** <https://invoice-recon-oavf.onrender.com> (API documentation at
[`/docs`](https://invoice-recon-oavf.onrender.com/docs)). It runs on Render's free plan, so the
first visit after a quiet spell takes about a minute while the service wakes up.

![The dashboard: problems to look at, stat tiles, problems by type and the list of exceptions with reasons](docs/images/dashboard.jpg)

All data is synthetic. Every supplier, address and tax number is invented, and each PDF carries a
"synthetic test document" footer.

## Status

| Stage | What | State |
|---|---|---|
| 1 | Synthetic invoice and payment generator with answer keys | done |
| 2 | Manual timing run on batch B | workbook and scorer ready; run not done yet |
| 3 | Invoice field extraction, checked against the answer key | done; Claude reader not yet run on the live API |
| 4 | PostgreSQL schema and matching rules | done |
| 5 | FastAPI endpoints, dashboard page, GitHub Actions CI | done |
| 6 | Render deployment and daily matching job | done: live, matched daily at 06:00 UTC |
| 7 | Timed tool run on batch B, Power BI report, results | planned |

## Results

The headline figure, hours saved, comes in stage 7. A person reconciles the held-out batch B by hand
with a stopwatch ([method](benchmark/METHOD.md)), then the tool processes the same batch, and the
same code grades both against the batch's sealed answer key: time per document, data-entry accuracy,
payments matched, problems caught and false alarms. That comparison hasn't been run yet.

Measured so far, on the development batch A:

| What | Result |
|---|---|
| Reading invoice fields with the free rules reader | Every field right on all 45 text PDFs; all 5 scans sent for review |
| Matching, with every field read correctly (60 generated batches) | Every problem caught, no false alarms |
| Matching, with the rules reader | 13 of 14 problems caught, 44 of 48 payments matched; every miss traces back to an unreadable scan |

## Setup (Windows, PowerShell)

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pytest
```

The database steps need PostgreSQL 18 with a database and login for the app, and a `.env` file in the
project folder (never committed) holding the connection string:

```
DATABASE_URL=postgresql://recon:YOUR_APP_PASSWORD@localhost:5432/recon
```

Without `DATABASE_URL` the PostgreSQL tests are skipped and everything else still runs.

To make changes through the web service (uploads, matching, corrections), also set a token of your
own choosing in `.env`. Without it the service is read-only:

```
RECON_API_TOKEN=any-long-random-string
```

## Generating data

```powershell
python -m recon.datagen --batch A    # development batch, fixed seed, answer key visible
python -m recon.datagen --batch B    # held-out batch, random seed, answer key sealed
```

Each batch lands in `data/batch_<name>/`:

```
invoices/doc_001.pdf ... doc_050.pdf   supplier documents, shuffled
payments.csv                           bank export: payment_id, payment_date, payee, amount, currency, reference, method
answer_key.json                        (batch B: _sealed/answer_key.json) what the tool should conclude
manifest.json                          counts and generation details
```

An existing batch is never overwritten unless you pass `--force`.

### What a batch contains

13 fictional suppliers (UK, Germany, France, Netherlands, Italy, US) in GBP, EUR and USD, printed in
five layouts with each supplier's own date and number formats (`03/10/2026` vs `10/03/2026`,
`1,234.56` vs `1.234,56`). About one document in eight arrives as a scan with no text layer.

Each batch gets a random number of each of these cases, so the answers can't be worked out from the
counts:

| Case | Problem? | Expected flag |
|---|---|---|
| Wrong amount paid: VAT left off, digits swapped, bank charge deducted, overpaid | yes | `AMOUNT_MISMATCH` |
| Overdue invoice with no payment | yes | `MISSING_PAYMENT` |
| Same invoice received twice | yes | `DUPLICATE_INVOICE` |
| Same goods and amount billed again under a new number | yes | `SUSPECTED_DUPLICATE` |
| Payment that matches no invoice | yes | `UNMATCHED_PAYMENT` |
| Invoice paid twice | yes | `DUPLICATE_PAYMENT` |
| Paid in two instalments | no | |
| One payment covering two invoices | no | |
| Invoice paid net of a credit note | no | |
| Unpaid but not yet due | no | |
| Paid in full, with references that range from exact to blank | no | |

Batch A is for building and tuning the tool. Batch B is kept back for the timing benchmark: its
answer key stays sealed until the manual run is finished, and the tool is never tuned against it.

## Reading invoices

```powershell
python -m recon.extract read data/batch_A/invoices/doc_001.pdf   # one PDF, fields as JSON
python -m recon.extract eval --batch A                           # accuracy against the answer key
```

Two readers return the same result and go through the same checks:

- **rules** (default, free): reads the PDF's text layer by its printed labels ("Invoice no.",
  "Due date", "Total"...), the way template-based invoice capture works. It's instant, but it can't
  read scans, and every new supplier layout would need new rules.
- **claude** (`--reader claude --yes`): sends the PDF to the Claude API and gets the fields back as
  JSON that must match a fixed schema (structured outputs). It reads scans and unfamiliar layouts.
  It uses Claude Haiku 5.5 at low effort by default to keep the cost down; set `RECON_CLAUDE_MODEL`
  to change the model. Results are cached by file hash in `data/cache`, so a PDF is never paid for
  twice. It hasn't been run against the live API yet; the tests run it through the real SDK against
  a fake API on this machine.

Every result is checked before it's trusted: required fields present, subtotal plus tax equals the
total, due date after the issue date and within 120 days of it, and a known currency. Anything that
fails is marked `needs_review`.

Rules reader on batch A:

| | Documents fully right | Sent for review |
|---|---|---|
| Text PDFs | 45 of 45 (every field right) | 0 |
| Scanned PDFs | 0 of 5 | 5 of 5 |

No document was wrong without being sent for review. The perfect score on text PDFs is expected,
because the rules were written for these five layouts.

## Matching payments to invoices

```powershell
python -m recon.match eval --batch A      # read, match and grade in memory against the answer key
python -m recon.match run --batch A       # read the PDFs, store everything in PostgreSQL and match
python -m recon.match rematch --batch A   # match what's stored again: the daily job's step
python -m recon.db check                  # test the database connection
```

The matching rules are plain Python, not a model, so every decision can be explained and repeated.
Each match records the rule that made it and each flag carries a reason, such as "Underpaid by 15.00:
paid 7562.42 against 7577.42".

1. **Duplicates.** The same supplier and number twice is `DUPLICATE_INVOICE`. The same supplier and
   amount within 14 days, or on the same purchase order, is `SUSPECTED_DUPLICATE`.
2. **Each payment**, oldest first, goes to the supplier its payee name points to ("BRACKENFIELD OFFICE
   SUP" is Brackenfield Office Supplies Ltd). It is matched by the invoice numbers in its reference if
   there are any, otherwise by amount: one open invoice, an invoice less its credit note, or two
   invoices together.
3. **Each invoice** is then checked: overdue and unpaid is `MISSING_PAYMENT`, paid in full twice is
   `DUPLICATE_PAYMENT`, and paid a different total is `AMOUNT_MISMATCH`. A payment that matched
   nothing is `UNMATCHED_PAYMENT`.

Results:

| Reading | Problems caught | Payments matched | False alarms |
|---|---|---|---|
| Every field right (60 generated batches in the tests) | all | all | none |
| Rules reader on batch A | 13 of 14 | 44 of 48 | 5 |

On batch A every miss and false alarm traces back to one of the five scans the rules reader can't
read: payments for those invoices look unmatched, and the unread invoices can't be checked. The
rules were written knowing which kinds of problem the generator plants, so batch B tests them on
unseen data but not on new kinds of problem.

The schema lives in `src/recon/db/migrations` and is applied automatically. Tables: `batches`,
`documents`, `payments`, `match_runs`, `matches`, `flags`. Every matching run is kept. The views
`document_status`, `payment_status` and `exceptions` show the latest run per batch, ready for the
dashboard and Power BI.

## Web service and dashboard

```powershell
python -m recon.api     # then open http://127.0.0.1:8000
```

The dashboard shows the latest matching run for each batch: the number of problems to look at, stat
tiles (paid, not yet due, needing review, payments matched), problems by type, every flag with its
reason, and the documents waiting for a person to review. Interactive API documentation is at
`/docs`.

| Method and path | What it does |
|---|---|
| `GET /health` | Service and database status |
| `GET /api/batches` | Batches with document, payment and flag counts |
| `GET /api/batches/{name}` | Summary of the latest run |
| `GET /api/batches/{name}/exceptions?flag=` | Flags with reasons |
| `GET /api/batches/{name}/documents?outcome=` | Documents: paid, open, overdue, problem, needs_review... |
| `GET /api/batches/{name}/payments?outcome=` | Payments: matched, problem, unmatched |
| `POST /api/batches` | Create a batch (name and statement date) |
| `POST /api/batches/{name}/documents` | Upload PDFs; each is read and checked |
| `POST /api/batches/{name}/payments` | Upload the bank export (CSV) |
| `POST /api/batches/{name}/match` | Run matching now |
| `PATCH /api/documents/{id}` | A reviewer's corrections to a document's fields |

Reading is open. Every `POST` and `PATCH` needs `Authorization: Bearer <RECON_API_TOKEN>`, so a public
demo can't be changed, or used to spend Claude API credit, by visitors. Uploads use the free rules
reader unless `RECON_READER=claude` is set.

## Continuous integration

GitHub Actions runs the whole test suite on every pull request and every push to `main`, on Ubuntu
with Python 3.14 (what Render runs) and 3.15 (what development uses), each with a PostgreSQL 18
database created for the run. The PostgreSQL tests are required there, so they can't be skipped
silently.

## Deployment

[`render.yaml`](render.yaml) describes the Render deployment: the web service and a PostgreSQL 18
database, both on free plans. Render deploys `main` only after the tests pass. On an empty database
the service loads the synthetic demo batch by itself, which matters because Render's free databases
are deleted after 30 days. A free GitHub Actions schedule
([`daily-match.yml`](.github/workflows/daily-match.yml)) wakes the service every morning and matches
every batch again. Step-by-step setup: [DEPLOY.md](DEPLOY.md). The live service is at
<https://invoice-recon-oavf.onrender.com>.

## Manual timing benchmark

```powershell
python -m recon.benchmark sheet --batch B    # Excel workbook to fill in during the run
python -m recon.benchmark score --batch B    # afterwards: time, accuracy, problems caught
```

The workbook has the 50 documents linked from the Invoices tab, the payments already loaded, drop-down
flags and a stopwatch table. The scorer compares it with the sealed answer key and reports minutes per
document, data-entry accuracy, payment matching, problems caught and false alarms. The tool's own run
will be scored with the same measures. The rules for the run are in
[benchmark/METHOD.md](benchmark/METHOD.md).
