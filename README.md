# Invoice and payment reconciliation

A tool that reads supplier invoices (PDF), matches them to a bank payments export (CSV) and flags
problems: wrong amounts, missing payments, duplicate invoices and duplicate payments. The headline
measurement is time saved: matching 50 invoices by hand versus with the tool.

All data is synthetic. Every supplier, address and tax number is invented, and each PDF carries a
"synthetic test document" footer.

## Status

| Stage | What | State |
|---|---|---|
| 1 | Synthetic invoice and payment generator with answer keys | done |
| 2 | Manual timing run on batch B | workbook and scorer ready; run not done yet |
| 3 | Invoice field extraction, checked against the answer key | planned |
| 4 | PostgreSQL schema and matching rules | planned |
| 5 | FastAPI endpoints, dashboard page, GitHub Actions CI | planned |
| 6 | Render deployment and daily matching job | planned |
| 7 | Timed tool run on batch B, Power BI report, results | planned |

## Setup (Windows, PowerShell)

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pytest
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
