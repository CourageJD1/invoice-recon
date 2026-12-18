"""Matches payments to invoices and raises problem flags. Pure Python, no database.

Every match keeps the rule that made it, so each decision can be explained.

1. Duplicates first. Documents from the same supplier with the same number are one
   document received more than once (DUPLICATE_INVOICE); only the first copy takes
   part in matching. Invoices from the same supplier for the same amount, issued
   within 14 days of each other or on the same purchase order, are a suspected
   duplicate (SUSPECTED_DUPLICATE).
2. Each payment, oldest first, is matched to the supplier its payee name points to:
   a. by reference: invoice and credit note numbers quoted in the reference;
   b. by amount: the oldest open invoice for exactly the amount, an invoice less its
      credit note, or two open invoices together;
   c. failing that, an invoice already paid in full for exactly this amount, which
      makes this a likely second payment.
   A payee that matches no supplier is only matched by reference.
3. Then each invoice is checked: unpaid after its due date (MISSING_PAYMENT), paid
   in full more than once (DUPLICATE_PAYMENT), or paid a different amount in total
   (AMOUNT_MISMATCH). A payment that matched nothing is UNMATCHED_PAYMENT.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Hashable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import combinations

from recon import flags as F
from recon.fieldcheck import LEGAL_SUFFIXES, code

TOLERANCE = Decimal("0.01")
SUSPECT_WINDOW_DAYS = 14
PAYEE_MATCH = 0.5        # share of the payee's name words that must match the supplier's
SUPPLIER_MATCH = 0.8     # how alike two documents' supplier names must be to count as one supplier
FLAG_PRIORITY = (F.DUPLICATE_INVOICE, F.SUSPECTED_DUPLICATE, F.DUPLICATE_PAYMENT,
                 F.AMOUNT_MISMATCH, F.MISSING_PAYMENT, F.UNMATCHED_PAYMENT)
ZERO = Decimal("0")


@dataclass(frozen=True)
class Document:
    id: Hashable
    doc_type: str | None
    supplier_name: str | None
    number: str | None
    issue_date: date | None
    due_date: date | None
    currency: str | None
    total: Decimal | None
    related_invoice_number: str | None = None
    po_number: str | None = None

    @property
    def readable(self) -> bool:
        return None not in (self.doc_type, self.supplier_name, self.number, self.currency, self.total)


@dataclass(frozen=True)
class Payment:
    id: Hashable
    payment_date: date
    payee: str
    amount: Decimal
    currency: str
    reference: str = ""


@dataclass(frozen=True)
class Match:
    payment_id: Hashable
    document_id: Hashable
    allocated: Decimal    # the part of the payment applied to this document; negative for a credit note
    rule: str


@dataclass(frozen=True)
class Flag:
    flag: str
    reason: str
    document_id: Hashable | None = None
    payment_id: Hashable | None = None


@dataclass
class Reconciliation:
    matches: list[Match] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    unreadable: list[Hashable] = field(default_factory=list)   # documents without the fields to match

    def documents_for(self, payment_id: Hashable) -> list[Hashable]:
        return [m.document_id for m in self.matches if m.payment_id == payment_id]

    def document_flags(self) -> dict[Hashable, list[str]]:
        found = defaultdict(list)
        for f in self.flags:
            if f.document_id is not None:
                found[f.document_id].append(f.flag)
        return found

    def payment_flags(self) -> dict[Hashable, list[str]]:
        found = defaultdict(list)
        for f in self.flags:
            if f.payment_id is not None:
                found[f.payment_id].append(f.flag)
        return found


def primary_flag(names: Iterable[str]) -> str | None:
    """The one flag to show when an item has several."""
    present = set(names)
    return next((f for f in FLAG_PRIORITY if f in present), None)


# ----- names and references ---------------------------------------------------------

def name_words(name: str | None) -> list[str]:
    cleaned = re.sub(r"[.'’]", "", (name or "").lower())
    return [w for w in re.sub(r"[^a-z0-9]+", " ", cleaned).split() if len(w) > 1 and w not in LEGAL_SUFFIXES]


def _same_word(a: str, b: str) -> bool:
    """Equal, or one is an abbreviation of the other (SUP / supplies, TEL / telecom)."""
    return a == b or (min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)))


def name_similarity(payee: str | None, supplier: str | None) -> float:
    """Share of the payee's words found in the supplier's name. The first words must agree."""
    p, s = name_words(payee), name_words(supplier)
    if not p or not s or not _same_word(p[0], s[0]):
        return 0.0
    return sum(any(_same_word(word, other) for other in s) for word in p) / len(p)


def mentions(reference: str, number: str, *, digits_ok: bool) -> bool:
    """Does the payment reference quote this document number?

    Tries the number as printed (spacing ignored, not inside a longer code), then,
    if allowed, its digits alone: "INV 11928" or "11928" both quote INV-11928.
    """
    ref = reference.upper()
    chars = [re.escape(ch) for ch in number.upper() if not ch.isspace()]
    if chars and re.search(r"(?<![A-Z0-9])" + r"\s*".join(chars) + r"(?![A-Z0-9])", ref):
        return True
    if digits_ok:
        digits = re.sub(r"\D", "", number)
        return len(digits) >= 4 and digits in re.findall(r"\d+", ref)
    return False


# ----- the ledger the rules work on -------------------------------------------------------

def _order(doc: Document) -> tuple:
    return (doc.issue_date or date.min, str(doc.id))


class _Ledger:
    def __init__(self, documents: list[Document]):
        self.supplier_of: dict[Hashable, int] = {}
        self.supplier_names: list[str] = []
        for doc in documents:
            for i, name in enumerate(self.supplier_names):
                if min(name_similarity(doc.supplier_name, name),
                       name_similarity(name, doc.supplier_name)) >= SUPPLIER_MATCH:
                    self.supplier_of[doc.id] = i
                    break
            else:
                self.supplier_names.append(doc.supplier_name)
                self.supplier_of[doc.id] = len(self.supplier_names) - 1
        self.first_copy: dict[Hashable, Document] = {}
        self.invoices: list[Document] = []
        self.credits: list[Document] = []
        self.credits_for: dict[tuple, list[Document]] = defaultdict(list)
        self.settled: dict[Hashable, Decimal] = defaultdict(lambda: ZERO)
        self.paid_by: dict[Hashable, list[tuple[Payment, Decimal]]] = defaultdict(list)
        self.suspected: set[Hashable] = set()

    def key(self, doc: Document, number: str | None = None) -> tuple:
        return (self.supplier_of[doc.id], code(number if number is not None else doc.number))

    def payee_supplier(self, payee: str) -> int | None:
        scores = [(name_similarity(payee, name), i) for i, name in enumerate(self.supplier_names)]
        best = max(scores, default=(0.0, None))
        return best[1] if best[0] >= PAYEE_MATCH else None


# ----- the rules ------------------------------------------------------------------------------

def reconcile(documents: Iterable[Document], payments: Iterable[Payment], as_of: date) -> Reconciliation:
    docs = list(documents)
    result = Reconciliation(unreadable=[d.id for d in docs if not d.readable])
    readable = sorted((d for d in docs if d.readable), key=_order)
    ledger = _Ledger(readable)
    _find_duplicates(readable, ledger, result)
    for payment in sorted(payments, key=lambda p: (p.payment_date, str(p.id))):
        _match_payment(payment, ledger, result)
    _check_invoices(ledger, as_of, result)
    return result


def _find_duplicates(readable: list[Document], ledger: _Ledger, result: Reconciliation) -> None:
    copies = defaultdict(list)
    for doc in readable:
        copies[(*ledger.key(doc), doc.doc_type)].append(doc)
    for group in copies.values():
        for doc in group:
            ledger.first_copy[doc.id] = group[0]
        if len(group) > 1:
            kind = "Credit note" if group[0].doc_type == "credit_note" else "Invoice"
            for doc in group:
                result.flags.append(Flag(F.DUPLICATE_INVOICE,
                                         f"{kind} {doc.number} was received {len(group)} times", document_id=doc.id))

    ledger.invoices = [d for d in readable if d.doc_type == "invoice" and ledger.first_copy[d.id] is d]
    ledger.credits = [d for d in readable if d.doc_type == "credit_note" and ledger.first_copy[d.id] is d]
    for credit in ledger.credits:
        if credit.related_invoice_number:
            ledger.credits_for[ledger.key(credit, credit.related_invoice_number)].append(credit)

    same_amount = defaultdict(list)
    for inv in ledger.invoices:
        same_amount[(ledger.supplier_of[inv.id], inv.currency, inv.total)].append(inv)
    for group in same_amount.values():
        for a, b in combinations(group, 2):
            gap = abs((b.issue_date - a.issue_date).days) if a.issue_date and b.issue_date else None
            same_po = a.po_number is not None and a.po_number == b.po_number
            if (gap is not None and gap <= SUSPECT_WINDOW_DAYS) or same_po:
                why = f"{gap} day(s) apart" if gap is not None and gap <= SUSPECT_WINDOW_DAYS else "on the same purchase order"
                for doc, other in ((a, b), (b, a)):
                    result.flags.append(Flag(F.SUSPECTED_DUPLICATE,
                                             f"Same supplier and amount as {other.number}, {why}", document_id=doc.id))
                    ledger.suspected.add(doc.id)


def _match_payment(payment: Payment, ledger: _Ledger, result: Reconciliation) -> None:
    supplier = ledger.payee_supplier(payment.payee)
    pool = [d for d in ledger.invoices + ledger.credits
            if d.currency == payment.currency and (supplier is None or ledger.supplier_of[d.id] == supplier)]
    picked = _by_reference(payment, pool, ledger, digits_ok=supplier is not None)
    if picked is None and supplier is not None:
        picked = _by_amount(payment, pool, ledger)
    if not picked:
        why = ("the payee doesn't match any supplier" if supplier is None
               else "no invoice from this supplier matches its reference or amount")
        if result.unreadable:
            why += f"; {len(result.unreadable)} document(s) couldn't be read and may explain it"
        result.flags.append(Flag(F.UNMATCHED_PAYMENT, f"Matches nothing: {why}", payment_id=payment.id))
        return
    for doc, allocated, rule in picked:
        result.matches.append(Match(payment.id, doc.id, allocated, rule))
        ledger.settled[doc.id] += allocated
        ledger.paid_by[doc.id].append((payment, allocated))


def _by_reference(payment: Payment, pool: list[Document], ledger: _Ledger, *, digits_ok: bool):
    if not payment.reference.strip():
        return None
    named = [d for d in pool if mentions(payment.reference, d.number, digits_ok=digits_ok)]
    invoices = [d for d in named if d.doc_type == "invoice"]
    if not invoices:
        return None
    credits = [d for d in named if d.doc_type == "credit_note"]
    linked = [c for inv in invoices for c in ledger.credits_for[ledger.key(inv)] if c not in credits]
    for with_credits in (credits, credits + linked):
        expected = sum((i.total for i in invoices), ZERO) - sum((c.total for c in with_credits), ZERO)
        if abs(payment.amount - expected) <= TOLERANCE:
            rule = "reference" + (", less credit note" if with_credits else "")
            return [(i, i.total, rule) for i in invoices] + [(c, -c.total, rule) for c in with_credits]
    # The amount doesn't fit: spread it over the named invoices; the invoice check decides what that means.
    picked, left = [], payment.amount
    for i, inv in enumerate(invoices):
        outstanding = max(inv.total - ledger.settled[inv.id], ZERO)
        share = left if i == len(invoices) - 1 else min(left, outstanding)
        picked.append((inv, share, "reference, amount differs"))
        left -= share
    return picked


def _by_amount(payment: Payment, pool: list[Document], ledger: _Ledger):
    invoices = sorted((d for d in pool if d.doc_type == "invoice"), key=_order)
    open_ = [i for i in invoices if ledger.settled[i.id] == ZERO]

    exact = [i for i in open_ if abs(i.total - payment.amount) <= TOLERANCE]
    if exact:
        return [(exact[0], payment.amount, "amount" if len(exact) == 1 else "amount, oldest of several")]
    for inv in open_:
        for credit in ledger.credits_for[ledger.key(inv)]:
            if abs(inv.total - credit.total - payment.amount) <= TOLERANCE:
                return [(inv, inv.total, "amount, less credit note"), (credit, -credit.total, "amount, less credit note")]
    for a, b in combinations(open_, 2):
        if abs(a.total + b.total - payment.amount) <= TOLERANCE:
            return [(a, a.total, "amount, two invoices"), (b, b.total, "amount, two invoices")]
    paid = [i for i in invoices
            if ledger.settled[i.id] >= i.total and abs(i.total - payment.amount) <= TOLERANCE]
    if paid:
        return [(paid[0], payment.amount, "amount, invoice already paid")]
    return None


def _check_invoices(ledger: _Ledger, as_of: date, result: Reconciliation) -> None:
    for inv in ledger.invoices:
        paid = ledger.paid_by[inv.id]
        if not paid:
            if inv.id not in ledger.suspected and inv.due_date is not None and inv.due_date < as_of:
                result.flags.append(Flag(F.MISSING_PAYMENT,
                                         f"Due {inv.due_date.isoformat()}, nothing paid by {as_of.isoformat()}",
                                         document_id=inv.id))
            continue
        total_paid = sum((amount for _, amount in paid), ZERO)
        if len(paid) > 1 and all(abs(amount - inv.total) <= TOLERANCE for _, amount in paid):
            result.flags.append(Flag(F.DUPLICATE_PAYMENT, f"Paid in full {len(paid)} times", document_id=inv.id))
            for payment, _ in paid:
                result.flags.append(Flag(F.DUPLICATE_PAYMENT, f"One of {len(paid)} full payments of {inv.number}",
                                         payment_id=payment.id))
        elif abs(total_paid - inv.total) > TOLERANCE:
            gap = total_paid - inv.total
            why = (f"{'Overpaid' if gap > 0 else 'Underpaid'} by {abs(gap):,.2f}: "
                   f"paid {total_paid:,.2f} against {inv.total:,.2f}")
            result.flags.append(Flag(F.AMOUNT_MISMATCH, why, document_id=inv.id))
            for payment, _ in paid:
                result.flags.append(Flag(F.AMOUNT_MISMATCH, f"{why} on {inv.number}", payment_id=payment.id))
