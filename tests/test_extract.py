"""Extraction tests. The Claude reader runs through the real SDK against a fake
API on this machine, so no request leaves it and nothing is spent."""

import base64
import hashlib
import json
from datetime import date
from decimal import Decimal

import anthropic
import httpx2
import pytest

from recon.datagen.scenario import generate_batch
from recon.datagen.writer import write_batch
from recon.extract.__main__ import main
from recon.extract.claude import SYSTEM_PROMPT, ClaudeReader, InvoiceFields
from recon.extract.evaluate import evaluate, format_report
from recon.extract.model import Extraction
from recon.extract.pipeline import ExtractionCache, read_document
from recon.extract.rules import RulesReader, parse_printed_date
from recon.extract.validate import validate

USAGE = {"input_tokens": 1800, "output_tokens": 220}


@pytest.fixture(scope="module")
def batch_dir(tmp_path_factory):
    batch = generate_batch("T", seed=1001, as_of=date(2026, 10, 31))
    return write_batch(batch, tmp_path_factory.mktemp("data"), seal_answer_key=False)


@pytest.fixture(scope="module")
def key(batch_dir):
    return json.loads((batch_dir / "answer_key.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def answers(batch_dir, key):
    """What a perfect Claude would return for each PDF, keyed by the PDF's hash."""
    found = {}
    for name, t in key["documents"].items():
        digest = hashlib.sha256((batch_dir / "invoices" / name).read_bytes()).hexdigest()
        found[digest] = InvoiceFields(
            doc_type=t["doc_type"], supplier_name=t["supplier_name"], supplier_tax_id=t["supplier_tax_id"],
            number=t["number"], issue_date=t["issue_date"], due_date=t["due_date"], currency=t["currency"],
            po_number=t["po_number"], related_invoice_number=t["related_invoice_number"],
            subtotal=t["subtotal"], tax=t["tax"], total=t["total"],
        )
    return found


def fake_claude(answers=None, calls=None, *, status=200, stop_reason="end_turn"):
    """An Anthropic client whose HTTP requests are answered on this machine."""

    def handler(request):
        body = json.loads(request.content)
        if calls is not None:
            calls.append(body)
        if status != 200:
            return httpx2.Response(status, json={"type": "error", "error": {"type": "overloaded_error",
                                                                            "message": "Overloaded"}})
        pdf = base64.b64decode(body["messages"][0]["content"][0]["source"]["data"])
        content = []
        if stop_reason == "end_turn":
            fields = answers[hashlib.sha256(pdf).hexdigest()]
            content = [{"type": "text", "text": fields.model_dump_json()}]
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": body["model"],
            "content": content, "stop_reason": stop_reason, "stop_sequence": None, "usage": USAGE,
        })

    return anthropic.Anthropic(
        api_key="test-key-not-real",
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )


# ----- rules reader -----------------------------------------------------------------

def test_rules_reader_gets_every_text_pdf_right(batch_dir):
    result = evaluate(RulesReader(), batch_dir)
    text = result["by_kind"]["text"]
    assert text["all_fields_right"] == text["documents"] > 0
    assert result["silent_errors"] == []


def test_rules_reader_sends_scans_for_review(batch_dir, key):
    scanned = [name for name, d in key["documents"].items() if d["scanned"]]
    assert scanned
    for name in scanned:
        extraction = read_document((batch_dir / "invoices" / name).read_bytes(), name, RulesReader())
        assert extraction.status == "needs_review"
        assert "scan" in extraction.problems[0]


@pytest.mark.parametrize(
    ("printed", "month_first", "expected"),
    [
        ("03/10/2026", False, date(2026, 10, 3)),
        ("03/10/2026", True, date(2026, 3, 10)),
        ("25/10/2026", True, date(2026, 10, 25)),   # 25 can't be a month
        ("03.10.2026", False, date(2026, 10, 3)),
        ("03/10/26", False, date(2026, 10, 3)),
        ("3 October 2026", False, date(2026, 10, 3)),
        ("03-Oct-2026", False, date(2026, 10, 3)),
        ("Oct 3, 2026", False, date(2026, 10, 3)),
        ("2026-10-03", True, date(2026, 10, 3)),
        ("OF ISSUE", False, None),
        ("31/02/2026", False, None),
    ],
)
def test_parse_printed_date(printed, month_first, expected):
    assert parse_printed_date(printed, month_first=month_first) == expected


# ----- validation -------------------------------------------------------------------

def good_extraction(**changes) -> Extraction:
    values = dict(
        file="doc.pdf", source="test", doc_type="invoice", supplier_name="Example Ltd", number="INV-1",
        issue_date=date(2026, 10, 1), due_date=date(2026, 10, 31), currency="GBP",
        subtotal=Decimal("100.00"), tax=Decimal("20.00"), total=Decimal("120.00"),
    )
    return Extraction(**(values | changes))


def test_a_clean_extraction_passes():
    assert validate(good_extraction()).status == "ok"


@pytest.mark.parametrize(
    ("changes", "complaint"),
    [
        ({"total": Decimal("125.00")}, "doesn't equal the total"),
        ({"due_date": date(2026, 9, 1)}, "before the issue date"),
        ({"due_date": date(2027, 6, 1)}, "right way round"),
        ({"number": None}, "Missing: number"),
        ({"due_date": None}, "Missing: due_date"),
        ({"currency": "JPY"}, "Unexpected currency"),
    ],
)
def test_validation_catches_bad_values(changes, complaint):
    problems = validate(good_extraction(**changes)).problems
    assert any(complaint in p for p in problems), problems


def test_credit_notes_need_no_due_date():
    assert validate(good_extraction(doc_type="credit_note", due_date=None)).status == "ok"


# ----- Claude reader (fake API) ----------------------------------------------------------

def test_claude_request_carries_the_pdf_and_the_schema(batch_dir, key, answers):
    calls = []
    name = next(iter(key["documents"]))
    pdf = (batch_dir / "invoices" / name).read_bytes()
    extraction = ClaudeReader(client=fake_claude(answers, calls), model="claude-haiku-5-5").read(pdf, name)

    body = calls[0]
    assert body["model"] == "claude-haiku-5-5"
    assert body["system"] == SYSTEM_PROMPT
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    document = body["messages"][0]["content"][0]
    assert document["type"] == "document"
    assert document["source"]["media_type"] == "application/pdf"
    assert base64.b64decode(document["source"]["data"]) == pdf
    assert extraction.usage == USAGE
    assert extraction.number == key["documents"][name]["number"]


def test_claude_reader_handles_scans_too(batch_dir, answers):
    result = evaluate(ClaudeReader(client=fake_claude(answers)), batch_dir)
    assert result["overall"]["all_fields_right"] == result["overall"]["documents"]
    assert result["by_kind"]["scanned"]["all_fields_right"] > 0
    assert result["tokens"]["input"] == result["overall"]["documents"] * USAGE["input_tokens"]


def test_cache_means_each_pdf_is_paid_for_once(batch_dir, answers, tmp_path):
    calls = []
    reader = ClaudeReader(client=fake_claude(answers, calls))
    cache = ExtractionCache(tmp_path)
    first = evaluate(reader, batch_dir, cache=cache)
    second = evaluate(reader, batch_dir, cache=cache)
    # One call per distinct PDF: an identical resent copy is read from the cache.
    assert len(calls) == len(answers) <= first["overall"]["documents"]
    assert second["tokens"]["documents_sent"] == 0
    assert second["overall"] == first["overall"]
    assert "from cache" in format_report(second)


def test_a_refusal_goes_to_review(batch_dir, key):
    name = next(iter(key["documents"]))
    reader = ClaudeReader(client=fake_claude(stop_reason="refusal"))
    extraction = read_document((batch_dir / "invoices" / name).read_bytes(), name, reader)
    assert extraction.status == "needs_review"
    assert "declined" in extraction.problems[0]


def test_an_overloaded_api_is_retried_later_not_cached(batch_dir, key, tmp_path):
    name = next(iter(key["documents"]))
    cache = ExtractionCache(tmp_path)
    reader = ClaudeReader(client=fake_claude(status=529))
    extraction = read_document((batch_dir / "invoices" / name).read_bytes(), name, reader, cache)
    assert extraction.retry and "again later" in extraction.problems[0]
    assert not any(tmp_path.rglob("*.json"))


# ----- guards and command line --------------------------------------------------------------

def test_a_sealed_batch_is_refused(tmp_path):
    batch = generate_batch("S", seed=3, as_of=date(2026, 10, 31))
    sealed = write_batch(batch, tmp_path, seal_answer_key=True)
    with pytest.raises(PermissionError):
        evaluate(RulesReader(), sealed)


def test_command_line_read(batch_dir, key, capsys):
    name = next(n for n, d in key["documents"].items() if not d["scanned"])
    main(["read", str(batch_dir / "invoices" / name)])
    printed = json.loads(capsys.readouterr().out)
    assert printed["number"] == key["documents"][name]["number"]
    assert printed["status"] == "ok"


def test_command_line_wont_call_claude_without_yes(batch_dir, capsys):
    main(["eval", "--batch", "T", "--data", str(batch_dir.parent), "--reader", "claude"])
    assert "--yes" in capsys.readouterr().out
