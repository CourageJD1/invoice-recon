# Manual timing run: method

The run measures how long it takes a person to reconcile 50 supplier documents against a bank
payments export by hand, and how accurate the result is. The tool is later scored on the same
batch with the same measures, so the two can be compared like for like.

## Before you start

- Use batch B. Don't open any of its files before the stopwatch starts, and never open
  `data/batch_B/_sealed/` until the run is scored.
- Create the workbook:

  ```powershell
  python -m recon.benchmark sheet --batch B
  ```

- Have ready: Excel, a PDF viewer and a stopwatch (a phone is fine). Write down whether you use one
  screen or two.
- Close email and chat. Pick a time when you can work for a couple of hours with few interruptions.
  You can split the run across sessions: pause the stopwatch and note the break.

## Rules

- Work the way an accounts payable clerk would: open each PDF, type its details, then match the
  payments in Excel. Any Excel feature is allowed: filters, Find, sorting, SUMIF, VLOOKUP,
  conditional formatting, your own helper columns to the right of Note. Scripts, OCR and AI tools
  are not allowed.
- The statement date is at the top of the Start here tab. An invoice is overdue when its due date is
  before the statement date and nothing has been paid against it.
- Type dates as `YYYY-MM-DD` and amounts as plain numbers (`1.234,56` becomes `1234.56`). Credit
  note amounts stay positive, as printed.
- Read dates carefully. US suppliers print the month first.
- When one payment covers several invoices, put their numbers in one cell separated by commas.
- Don't insert or delete columns or rows in the workbook. The scorer reads fixed columns.
- Once the run is finished, don't go back and fix entries. Mistakes are part of the measurement.

## What is timed

One stopwatch runs from the moment you open the first PDF to the moment you set the last flag,
paused only for breaks. Note the reading at each checkpoint on the Start here tab:

| Phase | Work | Checkpoints |
|---|---|---|
| 1 | Open each PDF and type its details on the Invoices tab | after 10, 20, 30, 40 and 50 documents |
| 2 | Link each payment to its invoice(s) on the Payments tab | when every payment is done |
| 3 | Set a flag on every document and payment with a problem | when the run is finished |

You can flag problems you notice during phases 1 and 2. Phase 3 is the final pass to finish them.

Not timed: creating the workbook and loading the payments, which are already on the Payments tab.
In real life someone would also import the bank file, so the manual time here is slightly lower
than in practice. That keeps the comparison conservative.

## After the run

1. Save and close the workbook.
2. Score it:

   ```powershell
   python -m recon.benchmark score --batch B
   ```

   This prints the time per document, data-entry accuracy, payment matching, problems caught,
   missed problems and false alarms, and saves `data/batch_B/manual_score.json`.
3. Only now open the answer key if you want to look at what you missed.
4. Keep the filled-in workbook and the score file: they are the evidence for the headline number.

## Limits to state openly

- One person and one batch of 50 documents. That gives an indication, not a study.
- The person doing the run built the generator, so they know which kinds of problems exist,
  though not where they are. A second run by someone else would strengthen the result.
- Synthetic invoices are cleaner than real ones: one page each, no handwriting, no stamps.
- The payments arrive already loaded, so importing the bank file isn't counted.
