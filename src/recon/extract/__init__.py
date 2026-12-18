"""Reading invoice fields from supplier PDFs.

Two readers share one result type (``Extraction``) and one set of checks:

- ``RulesReader`` reads the PDF's text layer by its printed labels. Free and
  instant, but it can't read scans and only knows familiar layouts.
- ``ClaudeReader`` sends the PDF to the Claude API and gets the fields back as
  validated JSON. It reads scans and new layouts, costs a little per document,
  and its results are cached by file hash.

Run ``python -m recon.extract --help`` for the command line.
"""
