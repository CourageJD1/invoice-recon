import csv
import json
from datetime import date

import pypdfium2 as pdfium
import pytest

from recon.datagen.__main__ import main
from recon.datagen.formatting import format_number
from recon.datagen.scenario import PAYMENT_CSV_COLUMNS, generate_batch
from recon.datagen.writer import write_batch


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    batch = generate_batch("T", seed=1001, as_of=date(2026, 10, 31))
    batch_dir = write_batch(batch, tmp_path_factory.mktemp("data"), seal_answer_key=False)
    return batch, batch_dir


def _pdf_text(path) -> str:
    pdf = pdfium.PdfDocument(path)
    try:
        page = pdf[0]
        textpage = page.get_textpage()
        text = textpage.get_text_range()
        textpage.close()
        page.close()
        return text
    finally:
        pdf.close()


def test_every_document_is_a_one_page_pdf(written):
    batch, batch_dir = written
    files = sorted(p.name for p in (batch_dir / "invoices").iterdir())
    assert files == sorted(d.filename for d in batch.documents)
    for name in files:
        pdf = pdfium.PdfDocument(batch_dir / "invoices" / name)
        assert len(pdf) == 1
        pdf.close()


def test_text_pdfs_show_the_number_and_total(written):
    batch, batch_dir = written
    for d in batch.documents:
        if d.scanned:
            continue
        text = _pdf_text(batch_dir / "invoices" / d.filename)
        assert d.number in text, d.filename
        assert format_number(d.total, d.supplier.number_style) in text, d.filename


def test_scanned_pdfs_have_no_text_layer(written):
    batch, batch_dir = written
    scanned = [d for d in batch.documents if d.scanned]
    assert scanned
    for d in scanned:
        assert _pdf_text(batch_dir / "invoices" / d.filename).strip() == ""


def test_payments_csv_matches_the_batch(written):
    batch, batch_dir = written
    with open(batch_dir / "payments.csv", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    assert tuple(reader.fieldnames) == PAYMENT_CSV_COLUMNS
    assert rows == batch.payment_rows()


def test_answer_key_round_trips(written):
    batch, batch_dir = written
    key = json.loads((batch_dir / "answer_key.json").read_text(encoding="utf-8"))
    assert key == batch.answer_key()


def test_held_out_batch_is_sealed_and_protected(tmp_path, capsys):
    main(["--batch", "B", "--seed", "5", "--out", str(tmp_path)])
    batch_dir = tmp_path / "batch_B"
    assert (batch_dir / "_sealed" / "answer_key.json").exists()
    assert not (batch_dir / "answer_key.json").exists()
    printed = capsys.readouterr().out
    assert "sealed" in printed
    assert "amount_mismatch" not in printed          # counts would give the answers away

    with pytest.raises(FileExistsError):
        main(["--batch", "B", "--seed", "5", "--out", str(tmp_path)])
