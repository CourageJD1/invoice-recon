import json
from datetime import date
from decimal import Decimal

import pytest
from helpers import perfect_extractions

from recon import flags as F
from recon.datagen.scenario import generate_batch
from recon.datagen.writer import write_batch
from recon.extract.rules import RulesReader
from recon.grading import grade
from recon.match.__main__ import main
from recon.match.engine import (
    Document,
    Payment,
    mentions,
    name_similarity,
    primary_flag,
    reconcile,
)
from recon.match.evaluate import evaluate_batch, grading_rows, read_payments, to_document, to_payment

AS_OF = date(2026, 10, 31)


def flags_by_item(result) -> dict:
    found = {}
    for f in result.flags:
        found.setdefault(f.document_id if f.document_id is not None else f.payment_id, set()).add(f.flag)
    return found


def invoice(id, number, total, *, supplier="Brackenfield Office Supplies Ltd", issue=date(2026, 9, 1),
            due=date(2026, 10, 1), doc_type="invoice", related=None, po=None):
    return Document(id=id, doc_type=doc_type, supplier_name=supplier, number=number, issue_date=issue,
                    due_date=due, currency="GBP", total=Decimal(total), related_invoice_number=related, po_number=po)


def payment(id, amount, reference="", *, payee="BRACKENFIELD OFFICE SUP", when=date(2026, 10, 5)):
    return Payment(id=id, payment_date=when, payee=payee, amount=Decimal(amount), currency="GBP", reference=reference)


# ----- whole batches -------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(1, 61))
def test_with_perfect_reading_every_problem_is_caught(seed):
    batch = generate_batch("T", seed=seed, as_of=AS_OF)
    key = batch.answer_key()
    extractions, rows = perfect_extractions(key), batch.payment_rows()
    result = reconcile([to_document(e) for e in extractions], [to_payment(r) for r in rows], AS_OF)
    graded = grade(*grading_rows(extractions, rows, result), key)
    assert graded["problems"]["caught"] == graded["problems"]["total"], graded["problems"]["missed"]
    assert graded["false_alarms"] == []
    assert graded["matching"]["correct"] == graded["matching"]["payments"], graded["matching"]["wrong"]


@pytest.fixture(scope="module")
def batch_dir(tmp_path_factory):
    batch = generate_batch("T", seed=1001, as_of=AS_OF)
    return write_batch(batch, tmp_path_factory.mktemp("data"), seal_answer_key=False)


def test_with_the_rules_reader_every_error_comes_from_a_scan(batch_dir):
    key = json.loads((batch_dir / "answer_key.json").read_text(encoding="utf-8"))
    result = evaluate_batch(batch_dir, RulesReader())
    scanned = {name for name, d in key["documents"].items() if d["scanned"]}
    by_number = {(d["supplier_key"], d["number"]): name for name, d in key["documents"].items()}

    def documents_behind(item):
        case = next(c for c in key["cases"] if item in c["documents"] or item in c["payments"])
        return set(case["documents"]) | {by_number[(m["supplier_key"], m["number"])]
                                         for p in case["payments"] for m in key["payments"][p]["expected_matches"]}

    errors = ([a["item"] for a in result["false_alarms"]] + result["matching"]["wrong"]
              + [i for miss in result["problems"]["missed"] for i in miss["items"]])
    assert errors, "this batch has scans, so some errors are expected"
    for item in errors:
        assert documents_behind(item) & scanned, item


# ----- single rules -------------------------------------------------------------------------

def test_payee_names_match_their_supplier():
    supplier = "Brackenfield Office Supplies Ltd"
    assert name_similarity("BRACKENFIELD OFFICE SUP", supplier) == 1.0
    assert name_similarity("Brackenfield Ltd", supplier) == 1.0
    assert name_similarity("CORRIEBANK FM", "Corriebank Facilities Management Ltd") >= 0.5
    assert name_similarity("TALLOWMERE P&D LTD", "Tallowmere Print & Design Ltd") == 1.0
    assert name_similarity("FENNICK AND ROWE", "Fennick & Rowe LLP") == 1.0
    assert name_similarity("MARLOW EVENT HIRE", supplier) == 0.0


def test_references_quote_numbers():
    assert mentions("Invoice INV-11928", "INV-11928", digits_ok=False)
    assert mentions("403/2026 less NC 12/2026", "NC12/2026", digits_ok=False)
    assert mentions("INV 11928", "INV-11928", digits_ok=True)
    assert not mentions("INV 11928", "INV-11928", digits_ok=False)
    assert not mentions("KC391291", "KC39129", digits_ok=True)        # not inside a longer number
    assert not mentions("BRACKENFIELD OCT", "INV-11928", digits_ok=True)


def test_blank_reference_matches_by_amount():
    result = reconcile([invoice("a", "INV-1", "120.00"), invoice("b", "INV-2", "80.00")],
                       [payment("p", "80.00")], AS_OF)
    assert result.documents_for("p") == ["b"]
    assert flags_by_item(result) == {"a": {F.MISSING_PAYMENT}}


def test_one_payment_for_two_invoices():
    result = reconcile([invoice("a", "INV-1", "120.00"), invoice("b", "INV-2", "80.00")],
                       [payment("p", "200.00", "BRACKENFIELD STATEMENT")], AS_OF)
    assert sorted(result.documents_for("p")) == ["a", "b"]
    assert result.flags == []


def test_invoice_paid_net_of_its_credit_note():
    docs = [invoice("a", "INV-1", "120.00"),
            invoice("c", "CN-1", "20.00", doc_type="credit_note", due=None, related="INV-1")]
    result = reconcile(docs, [payment("p", "100.00", "INV-1")], AS_OF)
    assert sorted(result.documents_for("p")) == ["a", "c"]
    assert result.flags == []


def test_part_payments_that_add_up_are_fine_and_ones_that_dont_are_flagged():
    fine = reconcile([invoice("a", "INV-1", "120.00")],
                     [payment("p1", "50.00", "INV-1 part 1"), payment("p2", "70.00", "INV-1 balance")], AS_OF)
    assert fine.flags == []
    short = reconcile([invoice("a", "INV-1", "120.00")], [payment("p", "100.00", "INV-1")], AS_OF)
    assert flags_by_item(short) == {"a": {F.AMOUNT_MISMATCH}, "p": {F.AMOUNT_MISMATCH}}


def test_second_full_payment_with_a_vague_reference_is_a_duplicate_payment():
    result = reconcile([invoice("a", "INV-1", "120.00")],
                       [payment("p1", "120.00", "INV-1"),
                        payment("p2", "120.00", "BRACKENFIELD OCT", when=date(2026, 10, 9))], AS_OF)
    assert flags_by_item(result) == {"a": {F.DUPLICATE_PAYMENT}, "p1": {F.DUPLICATE_PAYMENT},
                                     "p2": {F.DUPLICATE_PAYMENT}}


def test_unpaid_invoices_are_flagged_only_once_overdue():
    docs = [invoice("late", "INV-1", "10.00", due=date(2026, 10, 30)),
            invoice("open", "INV-2", "20.00", due=date(2026, 11, 30))]
    assert flags_by_item(reconcile(docs, [], AS_OF)) == {"late": {F.MISSING_PAYMENT}}


def test_duplicate_and_suspected_duplicate_invoices():
    docs = [invoice("a", "INV-1", "120.00"), invoice("a2", "INV-1", "120.00"),
            invoice("b", "INV-7", "55.00", issue=date(2026, 9, 3), due=date(2026, 11, 20)),
            invoice("b2", "INV-9", "55.00", issue=date(2026, 9, 5), due=date(2026, 11, 20))]
    result = reconcile(docs, [payment("p", "120.00", "INV-1"), payment("q", "55.00")], AS_OF)
    found = flags_by_item(result)
    assert found["a"] == found["a2"] == {F.DUPLICATE_INVOICE}
    assert found["b"] == found["b2"] == {F.SUSPECTED_DUPLICATE}
    assert result.documents_for("q") == ["b"]                 # the older one gets the payment
    assert "p" not in found and "q" not in found


def test_unknown_payee_is_unmatched_and_unreadable_documents_are_mentioned():
    unreadable = Document(id="scan", doc_type=None, supplier_name=None, number=None, issue_date=None,
                          due_date=None, currency=None, total=None)
    result = reconcile([invoice("a", "INV-1", "120.00"), unreadable],
                       [payment("p", "120.00", payee="MARLOW EVENT HIRE")], AS_OF)
    flag = next(f for f in result.flags if f.payment_id == "p")
    assert flag.flag == F.UNMATCHED_PAYMENT
    assert "couldn't be read" in flag.reason
    assert result.unreadable == ["scan"]


def test_the_most_serious_flag_is_shown_first():
    assert primary_flag([F.MISSING_PAYMENT, F.DUPLICATE_INVOICE]) == F.DUPLICATE_INVOICE
    assert primary_flag([]) is None


# ----- input files and command line ---------------------------------------------------------

def test_an_excel_saved_payments_file_gets_a_clear_error(tmp_path):
    (tmp_path / "payments.csv").write_text(
        "payment_id,payment_date,payee,amount,currency,reference,method\n"
        "PMT-0001,8/5/2026,PEBBLESTONE,1066.8,GBP,#4312,BACS\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Excel"):
        read_payments(tmp_path)


def test_command_line_eval(batch_dir, capsys):
    main(["eval", "--batch", "T", "--data", str(batch_dir.parent)])
    assert "Problems caught" in capsys.readouterr().out


def test_command_line_refuses_a_sealed_batch(tmp_path):
    write_batch(generate_batch("S", seed=3, as_of=AS_OF), tmp_path, seal_answer_key=True)
    with pytest.raises(SystemExit):
        main(["eval", "--batch", "S", "--data", str(tmp_path)])
