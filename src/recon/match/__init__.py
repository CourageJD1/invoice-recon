"""Matching payments to invoices and flagging problems.

``engine.reconcile`` is pure Python and works on any documents and payments.
``evaluate`` grades it on a generated batch; the command line also stores
everything in PostgreSQL. Run ``python -m recon.match --help``.
"""
