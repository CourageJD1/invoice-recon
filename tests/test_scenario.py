from collections import Counter
from datetime import date, timedelta

import pytest

from recon import flags
from recon.datagen.scenario import CASE_RANGES, MIN_DOCUMENTS, generate_batch

AS_OF = date(2026, 10, 31)
FLAGGED_PAYMENT_KINDS = {"amount_mismatch", "unmatched_payment", "duplicate_payment"}


@pytest.fixture(scope="module", params=[1001, 7, 424242])
def batch(request):
    return generate_batch("T", seed=request.param, as_of=AS_OF)


def test_same_seed_gives_the_same_batch():
    first = generate_batch("T", seed=99, as_of=AS_OF)
    second = generate_batch("T", seed=99, as_of=AS_OF)
    assert first.answer_key() == second.answer_key()
    assert first.payment_rows() == second.payment_rows()


def test_different_seeds_give_different_batches():
    first = generate_batch("T", seed=1, as_of=AS_OF)
    second = generate_batch("T", seed=2, as_of=AS_OF)
    assert first.answer_key()["documents"] != second.answer_key()["documents"]


def test_too_few_documents_is_rejected():
    with pytest.raises(ValueError):
        generate_batch("T", seed=1, as_of=AS_OF, n_documents=MIN_DOCUMENTS - 1)


def test_batch_shape(batch):
    assert len(batch.documents) == 50
    assert len({d.filename for d in batch.documents}) == 50
    assert len({p.payment_id for p in batch.payments}) == len(batch.payments)
    counts = Counter(c.kind for c in batch.cases)
    for kind, (low, high) in CASE_RANGES.items():
        assert low <= counts[kind] <= high, kind
    assert any(d.scanned for d in batch.documents)


def test_every_document_and_payment_belongs_to_exactly_one_case(batch):
    case_docs = [d.filename for c in batch.cases for d in c.documents]
    case_payments = [p.payment_id for c in batch.cases for p in c.payments]
    assert sorted(case_docs) == sorted(d.filename for d in batch.documents)
    assert sorted(case_payments) == sorted(p.payment_id for p in batch.payments)


def test_amounts_add_up(batch):
    for d in batch.documents:
        assert d.subtotal == sum(li.amount for li in d.lines)
        assert d.total == d.subtotal + d.tax
        assert d.total > 0


def test_numbers_repeat_only_for_planted_duplicates(batch):
    seen = Counter((d.supplier.key, d.doc_type, d.number) for d in batch.documents)
    repeated = {k for k, n in seen.items() if n > 1}
    planted = {
        (d.supplier.key, d.doc_type, d.number)
        for c in batch.cases if c.kind == "duplicate_invoice" for d in c.documents
    }
    assert repeated == planted


def test_totals_repeat_only_for_suspected_duplicates(batch):
    originals = [d for d in batch.documents if d.doc_type == "invoice" and d.copy_of is None]
    seen = Counter((d.supplier.key, d.total) for d in originals)
    repeated = {k for k, n in seen.items() if n > 1}
    planted = {
        (d.supplier.key, d.total)
        for c in batch.cases if c.kind == "suspected_duplicate" for d in c.documents
    }
    assert repeated == planted


def test_payment_dates_are_plausible(batch):
    for p in batch.payments:
        assert p.payment_date <= batch.as_of
        for d in p.expected_docs:
            assert p.payment_date > d.issue_date


def test_cases_behave_as_described(batch):
    paid = {id(d) for p in batch.payments for d in p.expected_docs}
    numbers = {d.number for d in batch.documents}
    for c in batch.cases:
        docs, pays = c.documents, c.payments
        match c.kind:
            case "clean":
                assert pays[0].amount == docs[0].total
            case "amount_mismatch":
                assert pays[0].amount != docs[0].total
            case "missing_payment":
                assert not pays and id(docs[0]) not in paid
                assert docs[0].due_date <= batch.as_of - timedelta(days=7)
            case "open_not_due":
                assert not pays and id(docs[0]) not in paid
                assert docs[0].due_date > batch.as_of
            case "duplicate_invoice":
                first, copy = docs
                assert first.number == copy.number and first.total == copy.total
                assert len(pays) == 1
            case "suspected_duplicate":
                first, second = docs
                assert first.supplier is second.supplier
                assert first.number != second.number and first.total == second.total
                assert id(second) not in paid and second.due_date > batch.as_of
            case "unmatched_payment":
                assert not pays[0].expected_docs
                assert pays[0].reference not in numbers
            case "duplicate_payment":
                assert len(pays) == 2 and all(p.amount == docs[0].total for p in pays)
            case "partial_payment":
                assert len(pays) == 2 and sum(p.amount for p in pays) == docs[0].total
                assert all(p.amount < docs[0].total for p in pays)
            case "combined_payment":
                assert pays[0].amount == docs[0].total + docs[1].total
            case "credit_note":
                invoice, credit = docs
                assert credit.doc_type == "credit_note" and credit.related is invoice
                assert 0 < pays[0].amount == invoice.total - credit.total
            case other:
                pytest.fail(f"untested case kind {other}")


def test_flags_line_up_with_problem_cases(batch):
    key = batch.answer_key()
    flagged_docs = {name for name, d in key["documents"].items() if d["expected_flags"]}
    problem_docs = {name for c in key["cases"] if c["problem"] for name in c["documents"]}
    assert flagged_docs == problem_docs

    flagged_payments = {pid for pid, p in key["payments"].items() if p["expected_flags"]}
    expected = {pid for c in key["cases"] if c["kind"] in FLAGGED_PAYMENT_KINDS for pid in c["payments"]}
    assert flagged_payments == expected
    assert all(f in flags.ALL_FLAGS for d in key["documents"].values() for f in d["expected_flags"])
