"""Builds one batch of synthetic invoices and payments with known, planted problems.

A batch is a set of supplier documents (invoices and credit notes) plus a bank
payments export. Some documents and payments are clean, some carry a planted
problem (wrong amount, missing payment, duplicates...), and some are awkward
but correct (part payments, one payment for two invoices, credit notes).
What the matching engine should conclude is recorded in the answer key.

Everything here is driven by one seeded random generator, so the same seed
always gives the same batch.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .. import flags
from .catalog import CUSTOMER_NAME, OTHER_PAYEES, SUPPLIERS, Product, Supplier
from .formatting import MONTHS

GENERATOR_VERSION = "0.1.0"
CENT = Decimal("0.01")

# How many cases of each kind a batch gets: a random number in this range,
# so nobody can work out a batch's answers from the counts.
CASE_RANGES: dict[str, tuple[int, int]] = {
    "amount_mismatch": (3, 5),
    "missing_payment": (3, 5),
    "duplicate_invoice": (1, 2),
    "suspected_duplicate": (1, 2),
    "unmatched_payment": (2, 3),
    "duplicate_payment": (1, 2),
    "partial_payment": (1, 3),
    "combined_payment": (1, 2),
    "credit_note": (1, 2),
    "open_not_due": (2, 3),
}
DOCS_PER_CASE = {
    "amount_mismatch": 1,
    "missing_payment": 1,
    "duplicate_invoice": 2,
    "suspected_duplicate": 2,
    "unmatched_payment": 0,
    "duplicate_payment": 1,
    "partial_payment": 1,
    "combined_payment": 2,
    "credit_note": 2,
    "open_not_due": 1,
}
PROBLEM_KINDS = frozenset({
    "amount_mismatch",
    "missing_payment",
    "duplicate_invoice",
    "suspected_duplicate",
    "unmatched_payment",
    "duplicate_payment",
})
MIN_CLEAN = 5
MIN_DOCUMENTS = sum(CASE_RANGES[k][1] * DOCS_PER_CASE[k] for k in CASE_RANGES) + MIN_CLEAN
SCAN_SHARE = 0.12   # share of documents that arrive as scans with no text layer

# How payment references are written (weights). Some say nothing useful,
# so the matcher has to fall back on payee and amount.
REF_STYLES = (
    ("exact", 35), ("invoice_word", 10), ("supplier_number", 15),
    ("inv_digits", 10), ("digits", 10), ("vague", 10), ("blank", 10),
)
STRONG_REF_STYLES = (("exact", 50), ("invoice_word", 20), ("supplier_number", 30))

PAYMENT_CSV_COLUMNS = ("payment_id", "payment_date", "payee", "amount", "currency", "reference", "method")


def money(value: Decimal | int | str) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class LineItem:
    description: str
    quantity: int
    unit_price: Decimal

    @property
    def amount(self) -> Decimal:
        return money(self.unit_price * self.quantity)


@dataclass(eq=False)
class Document:
    supplier: Supplier
    doc_type: str                       # "invoice" or "credit_note"
    issue_date: date
    due_date: date | None
    lines: list[LineItem]
    po_number: str | None = None
    related: Document | None = None     # credit note -> the invoice it reduces
    copy_of: Document | None = None     # exact duplicate -> the original
    number: str = ""
    scanned: bool | None = None
    filename: str = ""
    expected_flags: set[str] = field(default_factory=set)

    @property
    def subtotal(self) -> Decimal:
        return money(sum((line.amount for line in self.lines), Decimal(0)))

    @property
    def tax(self) -> Decimal:
        return money(self.subtotal * self.supplier.tax_rate / 100)

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.tax


@dataclass(eq=False)
class Payment:
    payee: str
    amount: Decimal
    currency: str
    payment_date: date
    method: str
    reference: str | Callable[[], str]
    expected_docs: list[Document] = field(default_factory=list)
    expected_flags: set[str] = field(default_factory=set)
    payment_id: str = ""


@dataclass
class Case:
    kind: str
    documents: list[Document]
    payments: list[Payment]
    note: str | Callable[[], str]

    @property
    def problem(self) -> bool:
        return self.kind in PROBLEM_KINDS


@dataclass
class Batch:
    name: str
    seed: int
    as_of: date
    documents: list[Document]
    payments: list[Payment]
    cases: list[Case]

    def payment_rows(self) -> list[dict[str, str]]:
        return [
            {
                "payment_id": p.payment_id,
                "payment_date": p.payment_date.isoformat(),
                "payee": p.payee,
                "amount": f"{p.amount:.2f}",
                "currency": p.currency,
                "reference": str(p.reference),
                "method": p.method,
            }
            for p in self.payments
        ]

    def answer_key(self) -> dict:
        def match_ref(d: Document) -> dict:
            return {"supplier_key": d.supplier.key, "doc_type": d.doc_type, "number": d.number}

        documents = {}
        for d in sorted(self.documents, key=lambda d: d.filename):
            documents[d.filename] = {
                "doc_type": d.doc_type,
                "supplier_key": d.supplier.key,
                "supplier_name": d.supplier.legal_name,
                "supplier_tax_id": d.supplier.tax_id,
                "number": d.number,
                "issue_date": d.issue_date.isoformat(),
                "due_date": d.due_date.isoformat() if d.due_date else None,
                "currency": d.supplier.currency,
                "po_number": d.po_number,
                "related_invoice_number": d.related.number if d.related else None,
                "subtotal": str(d.subtotal),
                "tax_rate": str(d.supplier.tax_rate),
                "tax": str(d.tax),
                "total": str(d.total),
                "lines": [
                    {
                        "description": li.description,
                        "quantity": li.quantity,
                        "unit_price": str(li.unit_price),
                        "amount": str(li.amount),
                    }
                    for li in d.lines
                ],
                "layout": d.supplier.layout,
                "scanned": bool(d.scanned),
                "expected_flags": sorted(d.expected_flags),
            }
        payments = {
            p.payment_id: {
                "expected_matches": [match_ref(d) for d in p.expected_docs],
                "expected_flags": sorted(p.expected_flags),
            }
            for p in self.payments
        }
        cases = [
            {
                "kind": c.kind,
                "problem": c.problem,
                "documents": sorted(d.filename for d in c.documents),
                "payments": sorted(p.payment_id for p in c.payments),
                "note": c.note,
            }
            for c in self.cases
        ]
        return {
            "batch": self.name,
            "seed": self.seed,
            "as_of": self.as_of.isoformat(),
            "generator_version": GENERATOR_VERSION,
            "customer": CUSTOMER_NAME,
            "summary": {
                "documents": len(self.documents),
                "payments": len(self.payments),
                "cases": dict(sorted(Counter(c.kind for c in self.cases).items())),
            },
            "documents": documents,
            "payments": payments,
            "cases": cases,
        }


def generate_batch(name: str, *, seed: int, as_of: date, n_documents: int = 50) -> Batch:
    if n_documents < MIN_DOCUMENTS:
        raise ValueError(f"a batch needs at least {MIN_DOCUMENTS} documents to fit every case")
    rng = random.Random(seed)
    builder = _Builder(rng, as_of)
    plan = {kind: rng.randint(low, high) for kind, (low, high) in CASE_RANGES.items()}
    for kind, count in plan.items():
        for _ in range(count):
            getattr(builder, kind)()
    while len(builder.documents) < n_documents:
        builder.clean()
    builder.finish()
    return Batch(name, seed, as_of, builder.documents, builder.payments, builder.cases)


def _transpose(amount: Decimal, rng: random.Random) -> Decimal | None:
    """Swap two neighbouring digits, the classic keying error: 1482.50 -> 1428.50."""
    digits = f"{amount:.2f}".replace(".", "")
    spots = [
        i for i in range(len(digits) - 1)
        if digits[i] != digits[i + 1] and not (i == 0 and digits[1] == "0")
    ]
    if not spots:
        return None
    i = rng.choice(spots)
    swapped = digits[:i] + digits[i + 1] + digits[i] + digits[i + 2:]
    return Decimal(f"{swapped[:-2]}.{swapped[-2:]}")


class _Builder:
    def __init__(self, rng: random.Random, as_of: date):
        self.rng = rng
        self.as_of = as_of
        self.documents: list[Document] = []
        self.payments: list[Payment] = []
        self.cases: list[Case] = []
        self._totals: set[tuple[str, Decimal]] = set()
        self._next_po = rng.randint(1200, 4800)
        self.number_start = {s.key: rng.randint(*s.number_range) for s in SUPPLIERS}

    # ----- small helpers -------------------------------------------------

    def supplier(self, where: Callable[[Supplier], bool] = lambda s: True) -> Supplier:
        return self.rng.choice([s for s in SUPPLIERS if where(s)])

    def days_ago(self, most: int, least: int) -> date:
        return self.as_of - timedelta(days=self.rng.randint(least, most))

    def _price(self, product: Product) -> Decimal:
        raw = self.rng.uniform(float(product.min_price), float(product.max_price))
        if product.max_price >= 100:
            return money(round(raw))
        return money(str(round(raw * 4) / 4))

    def _lines(self, supplier: Supplier) -> list[LineItem]:
        count = self.rng.randint(1, min(4, len(supplier.products)))
        products = self.rng.sample(supplier.products, count)
        return [LineItem(p.description, self.rng.randint(1, p.max_qty), self._price(p)) for p in products]

    def _clashes(self, supplier: Supplier, amount: Decimal) -> bool:
        return (supplier.key, amount) in self._totals

    def invoice(self, supplier: Supplier, issue_date: date) -> Document:
        """A new invoice whose total is unique for its supplier."""
        due = issue_date + timedelta(days=supplier.terms_days)
        for _ in range(200):
            doc = Document(supplier, "invoice", issue_date, due, self._lines(supplier))
            if not self._clashes(supplier, doc.total):
                break
        else:
            raise RuntimeError(f"could not find a unique invoice total for {supplier.key}")
        self._totals.add((supplier.key, doc.total))
        if self.rng.random() < 0.4:
            doc.po_number = f"PO-{self._next_po:05d}"
            self._next_po += self.rng.randint(1, 9)
        self.documents.append(doc)
        return doc

    def copy(self, original: Document, *, issue_date: date | None = None) -> Document:
        """Exact copy (same number) if no new date is given, else a re-bill with a new number."""
        lines = [LineItem(li.description, li.quantity, li.unit_price) for li in original.lines]
        if issue_date is None:
            doc = Document(original.supplier, original.doc_type, original.issue_date,
                           original.due_date, lines, original.po_number, copy_of=original)
        else:
            due = issue_date + timedelta(days=original.supplier.terms_days)
            doc = Document(original.supplier, "invoice", issue_date, due, lines, original.po_number)
        self.documents.append(doc)
        return doc

    def _make_credit_note(self, invoice: Document, issue_date: date) -> Document:
        line = self.rng.choice(invoice.lines)
        if len(invoice.lines) > 1 or line.quantity > 1:
            most = line.quantity if len(invoice.lines) > 1 else line.quantity - 1
            credit = LineItem(f"Returned: {line.description}", self.rng.randint(1, most), line.unit_price)
        else:
            share = Decimal(self.rng.choice(["0.10", "0.15", "0.20", "0.25"]))
            credit = LineItem(f"Price adjustment: {line.description}", 1, money(line.amount * share))
        doc = Document(invoice.supplier, "credit_note", issue_date, None, [credit], related=invoice)
        self.documents.append(doc)
        return doc

    def pay_date(self, doc: Document, *, earliest: date | None = None) -> date:
        target = doc.due_date + timedelta(days=self.rng.randint(-12, 10))
        low = doc.issue_date + timedelta(days=1)
        if earliest is not None:
            low = max(low, earliest)
        return min(max(target, low), self.as_of)

    def pay(self, docs: Document | Sequence[Document], amount: Decimal, *,
            reference: str | Callable[[], str], when: date | None = None) -> Payment:
        docs = [docs] if isinstance(docs, Document) else list(docs)
        s = docs[0].supplier
        payment = Payment(
            payee=self.rng.choice(s.payee_variants),
            amount=amount,
            currency=s.currency,
            payment_date=when or self.pay_date(docs[-1]),
            method=self.rng.choice(s.payment_methods),
            reference=reference,
            expected_docs=docs,
        )
        self.payments.append(payment)
        return payment

    def reference(self, doc: Document, styles=REF_STYLES) -> Callable[[], str]:
        """How the payer wrote the reference. Built later, once invoice numbers exist."""
        style = self.rng.choices([s for s, _ in styles], weights=[w for _, w in styles])[0]
        s = doc.supplier

        def build() -> str:
            number = doc.number
            digits = "".join(ch for ch in number if ch.isdigit())
            return {
                "exact": number,
                "invoice_word": f"Invoice {number}",
                "supplier_number": f"{s.short_name} {number}",
                "inv_digits": f"INV {digits}",
                "digits": digits,
                "vague": f"{s.short_name} {MONTHS[doc.issue_date.month - 1][:3].upper()}",
                "blank": "",
            }[style]

        return build

    def case(self, kind: str, documents: list[Document], payments: list[Payment],
             note: str | Callable[[], str]) -> None:
        self.cases.append(Case(kind, documents, payments, note))

    # ----- case builders -------------------------------------------------

    def clean(self) -> None:
        s = self.supplier()
        inv = self.invoice(s, self.days_ago(100, 3))
        p = self.pay(inv, inv.total, reference=self.reference(inv))
        self.case("clean", [inv], [p], "Paid in full")

    def amount_mismatch(self) -> None:
        kind = self.rng.choice(["net_only", "transposed", "bank_charge", "overpaid"])
        if kind == "net_only":
            s = self.supplier(lambda s: s.tax_rate > 0)
        elif kind == "bank_charge":
            s = self.supplier(lambda s: s.currency != "GBP")
        else:
            s = self.supplier()
        inv = self.invoice(s, self.days_ago(100, 5))
        amount = None
        if kind == "net_only":
            amount, note = inv.subtotal, f"Paid the net amount; the {s.tax_label} was left off"
        elif kind == "transposed":
            amount, note = _transpose(inv.total, self.rng), "Two digits swapped when the payment was keyed in"
        elif kind == "bank_charge":
            fee = money(self.rng.choice(["10", "12.50", "15", "20", "25"]))
            amount, note = inv.total - fee, f"A {fee} bank charge was taken off the payment"
        if amount is None or amount <= 0 or self._clashes(s, amount):
            extra = money(self.rng.choice(["10", "50", "100"]))
            amount, note = inv.total + extra, f"Overpaid by {extra}"
        p = self.pay(inv, amount, reference=self.reference(inv, STRONG_REF_STYLES))
        inv.expected_flags.add(flags.AMOUNT_MISMATCH)
        p.expected_flags.add(flags.AMOUNT_MISMATCH)
        self.case("amount_mismatch", [inv], [p], note)

    def missing_payment(self) -> None:
        s = self.supplier()
        inv = self.invoice(s, self.days_ago(max(100, s.terms_days + 30), s.terms_days + 7))
        inv.expected_flags.add(flags.MISSING_PAYMENT)
        self.case("missing_payment", [inv], [],
                  f"Due {inv.due_date.isoformat()}, still unpaid on {self.as_of.isoformat()}")

    def open_not_due(self) -> None:
        s = self.supplier()
        inv = self.invoice(s, self.days_ago(s.terms_days - 1, 1))
        self.case("open_not_due", [inv], [], f"Unpaid, but not due until {inv.due_date.isoformat()}")

    def duplicate_invoice(self) -> None:
        s = self.supplier()
        inv = self.invoice(s, self.days_ago(100, 5))
        dup = self.copy(inv)
        dup.scanned = self.rng.random() < 0.5
        p = self.pay(inv, inv.total, reference=self.reference(inv))
        for d in (inv, dup):
            d.expected_flags.add(flags.DUPLICATE_INVOICE)
        self.case("duplicate_invoice", [inv, dup], [p],
                  lambda: f"Invoice {inv.number} was received twice; it should be paid once")

    def suspected_duplicate(self) -> None:
        s = self.supplier()
        second_issue = self.days_ago(s.terms_days - 1, 1)
        gap = self.rng.randint(1, 4)
        first = self.invoice(s, second_issue - timedelta(days=gap))
        second = self.copy(first, issue_date=second_issue)
        p = self.pay(first, first.total, reference=self.reference(first))
        for d in (first, second):
            d.expected_flags.add(flags.SUSPECTED_DUPLICATE)
        self.case("suspected_duplicate", [first, second], [p],
                  lambda: f"{second.number} bills the same goods and amount as {first.number}, "
                          f"{gap} day(s) later; {first.number} is already paid")

    def unmatched_payment(self) -> None:
        if self.rng.random() < 0.5:
            payee = self.rng.choice(OTHER_PAYEES)
            amount = money(Decimal(self.rng.randint(4000, 90000)) / 100)
            reference = self.rng.choice(["ORDER 88213", "SUBSCRIPTION", "", "BOOKING NOV"])
            p = Payment(payee, amount, "GBP", self.days_ago(90, 1), "Faster Payment", reference)
            note = f"Paid {payee}, who has no invoices on file"
        else:
            s = self.supplier()
            start = self.number_start[s.key]
            fake = s.invoice_number(self.rng.randint(max(1, start // 2), start - 1), self.as_of.year)
            while True:
                amount = money(Decimal(self.rng.randint(5000, 200000)) / 100)
                if not self._clashes(s, amount):
                    break
            p = Payment(self.rng.choice(s.payee_variants), amount, s.currency, self.days_ago(90, 1),
                        self.rng.choice(s.payment_methods), fake)
            note = f"Paid {s.legal_name} quoting {fake}, an invoice that isn't in this batch"
        p.expected_flags.add(flags.UNMATCHED_PAYMENT)
        self.payments.append(p)
        self.case("unmatched_payment", [], [p], note)

    def duplicate_payment(self) -> None:
        s = self.supplier()
        inv = self.invoice(s, self.days_ago(100, 15))
        first = self.pay(inv, inv.total, reference=self.reference(inv, STRONG_REF_STYLES))
        when = min(first.payment_date + timedelta(days=self.rng.randint(1, 9)), self.as_of)
        second = self.pay(inv, inv.total, reference=self.reference(inv), when=when)
        for item in (inv, first, second):
            item.expected_flags.add(flags.DUPLICATE_PAYMENT)
        self.case("duplicate_payment", [inv], [first, second],
                  lambda: f"Invoice {inv.number} was paid twice")

    def partial_payment(self) -> None:
        s = self.supplier()
        inv = self.invoice(s, self.days_ago(100, 40))
        share = Decimal(self.rng.choice(["0.3", "0.4", "0.5", "0.6"]))
        first_amount = money(inv.total * share)
        labels = self.rng.choice([("PART 1", "PART 2"), ("instalment 1", "instalment 2"),
                                  ("part payment", "balance")])
        first = self.pay(inv, first_amount, reference=lambda: f"{inv.number} {labels[0]}")
        when = min(first.payment_date + timedelta(days=self.rng.randint(7, 30)), self.as_of)
        second = self.pay(inv, inv.total - first_amount,
                          reference=lambda: f"{inv.number} {labels[1]}", when=when)
        self.case("partial_payment", [inv], [first, second],
                  "Paid in two parts that add up to the invoice total")

    def combined_payment(self) -> None:
        s = self.supplier()
        first = self.invoice(s, self.days_ago(100, 25))
        second = self.invoice(s, first.issue_date + timedelta(days=self.rng.randint(2, 20)))
        style = self.rng.choice(["both", "slash", "supplier", "statement", "blank"])

        def reference() -> str:
            month = MONTHS[second.issue_date.month - 1][:3].upper()
            return {
                "both": f"{first.number} {second.number}",
                "slash": f"{first.number}/{second.number}",
                "supplier": f"{s.short_name} {first.number} + {second.number}",
                "statement": f"{s.short_name} STATEMENT {month}",
                "blank": "",
            }[style]

        p = self.pay([first, second], first.total + second.total, reference=reference)
        self.case("combined_payment", [first, second], [p], "One payment covers two invoices")

    def credit_note(self) -> None:
        s = self.supplier()
        inv = self.invoice(s, self.days_ago(100, 30))
        cn = self._make_credit_note(inv, inv.issue_date + timedelta(days=self.rng.randint(3, 15)))
        style = self.rng.choice(["less", "slash", "invoice_only"])

        def reference() -> str:
            return {
                "less": f"{inv.number} less {cn.number}",
                "slash": f"{inv.number} / {cn.number}",
                "invoice_only": inv.number,
            }[style]

        when = self.pay_date(inv, earliest=cn.issue_date + timedelta(days=1))
        p = self.pay([inv, cn], inv.total - cn.total, reference=reference, when=when)
        self.case("credit_note", [inv, cn], [p],
                  lambda: f"Paid {inv.number} minus credit note {cn.number}")

    # ----- finishing ------------------------------------------------------

    def finish(self) -> None:
        for doc in self.documents:
            if doc.scanned is None:
                doc.scanned = self.rng.random() < SCAN_SHARE
        self._number_documents()

        order = list(self.documents)
        self.rng.shuffle(order)               # so duplicates don't sit next to each other
        for i, doc in enumerate(order, 1):
            doc.filename = f"doc_{i:03d}.pdf"
        self.documents = order

        tiebreak = {id(p): self.rng.random() for p in self.payments}
        self.payments.sort(key=lambda p: (p.payment_date, tiebreak[id(p)]))
        for i, p in enumerate(self.payments, 1):
            p.payment_id = f"PMT-{i:04d}"
            if callable(p.reference):
                p.reference = p.reference()
        for c in self.cases:
            if callable(c.note):
                c.note = c.note()

    def _number_documents(self) -> None:
        position = {id(d): i for i, d in enumerate(self.documents)}
        for s in SUPPLIERS:
            mine = [d for d in self.documents if d.supplier is s and d.copy_of is None]
            invoices = sorted((d for d in mine if d.doc_type == "invoice"),
                              key=lambda d: (d.issue_date, position[id(d)]))
            n = self.number_start[s.key]
            for d in invoices:
                d.number = s.invoice_number(n, d.issue_date.year)
                n += self.rng.randint(1, 25)
            credits = sorted((d for d in mine if d.doc_type == "credit_note"),
                             key=lambda d: (d.issue_date, position[id(d)]))
            m = self.rng.randint(10, 300)
            for d in credits:
                d.number = s.credit_number(m, d.issue_date.year)
                m += self.rng.randint(1, 6)
        for d in self.documents:
            if d.copy_of is not None:
                d.number = d.copy_of.number
