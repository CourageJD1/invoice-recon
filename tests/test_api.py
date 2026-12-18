"""API and dashboard tests against PostgreSQL (a throwaway schema per test)."""

import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from recon.api.app import create_app
from recon.api.settings import Settings
from recon.datagen.scenario import generate_batch
from recon.datagen.writer import write_batch

TOKEN = "test-token-not-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
AS_OF = date(2026, 10, 31)


@pytest.fixture
def client(pg_schema):
    app = create_app(Settings(api_token=TOKEN), connect_fn=pg_schema)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def batch_dir(tmp_path_factory):
    batch = generate_batch("T", seed=1001, as_of=AS_OF)
    return write_batch(batch, tmp_path_factory.mktemp("data"), seal_answer_key=False)


def upload_batch(client, batch_dir) -> list[dict]:
    assert client.post("/api/batches", json={"name": "T", "as_of": AS_OF.isoformat()}, headers=AUTH).status_code == 201
    files = [("files", (p.name, p.read_bytes(), "application/pdf"))
             for p in sorted((batch_dir / "invoices").glob("*.pdf"))]
    documents = client.post("/api/batches/T/documents", files=files, headers=AUTH)
    assert documents.status_code == 201, documents.text
    payments = client.post("/api/batches/T/payments", headers=AUTH,
                           files={"file": ("payments.csv", (batch_dir / "payments.csv").read_bytes(), "text/csv")})
    assert payments.status_code == 201, payments.text
    return documents.json()


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["database"] == "ok" and body["changes_enabled"] is True


def test_changes_need_the_right_token(client):
    batch = {"name": "T", "as_of": "2026-10-31"}
    assert client.post("/api/batches", json=batch).status_code == 401
    assert client.post("/api/batches", json=batch, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_without_a_configured_token_the_service_is_read_only(pg_schema):
    with TestClient(create_app(Settings(api_token=None), connect_fn=pg_schema)) as read_only:
        response = read_only.post("/api/batches", json={"name": "T", "as_of": "2026-10-31"},
                                  headers={"Authorization": "Bearer anything"})
        assert response.status_code == 403
        assert read_only.get("/api/batches").json() == []


def test_upload_match_review_and_dashboard(client, batch_dir):
    key = json.loads((batch_dir / "answer_key.json").read_text(encoding="utf-8"))
    uploaded = upload_batch(client, batch_dir)
    assert len(uploaded) == 50
    assert sum(d["status"] == "needs_review" for d in uploaded) == 5          # the scans

    before = client.get("/api/batches/T/documents").json()
    assert {d["outcome"] for d in before} == {"not matched yet"}

    summary = client.post("/api/batches/T/match", headers=AUTH).json()
    assert summary["documents"]["total"] == 50
    assert sum(summary["document_outcomes"].values()) == 50
    assert sum(summary["payment_outcomes"].values()) == summary["payments"]["total"] == 48
    assert summary["problems"]

    exceptions = client.get("/api/batches/T/exceptions").json()
    assert exceptions and all(e["reason"] and e["label"] for e in exceptions)
    wrong_amounts = client.get("/api/batches/T/exceptions", params={"flag": "AMOUNT_MISMATCH"}).json()
    assert wrong_amounts and {e["flag"] for e in wrong_amounts} == {"AMOUNT_MISMATCH"}

    page = client.get("/", params={"batch": "T"})
    assert page.status_code == 200
    assert "Problems by type" in page.text and "Wrong amount" in page.text

    # A reviewer types in one of the scans, and matching runs again.
    to_review = client.get("/api/batches/T/documents", params={"outcome": "needs_review"}).json()
    assert len(to_review) == 5
    doc = to_review[0]
    truth = key["documents"][doc["file_name"]]
    fix = {field: truth[field] for field in ("doc_type", "supplier_name", "number", "issue_date", "due_date",
                                             "currency", "po_number", "related_invoice_number",
                                             "subtotal", "tax", "total")}
    corrected = client.patch(f"/api/documents/{doc['id']}", json=fix, headers=AUTH).json()
    assert corrected["status"] == "ok", corrected
    client.post("/api/batches/T/match", headers=AUTH)
    assert len(client.get("/api/batches/T/documents", params={"outcome": "needs_review"}).json()) == 4

    listed = client.get("/api/batches").json()
    assert [b["name"] for b in listed] == ["T"] and listed[0]["documents"] == 50


def test_uploads_are_checked(client):
    client.post("/api/batches", json={"name": "T", "as_of": "2026-10-31"}, headers=AUTH)
    not_pdf = client.post("/api/batches/T/documents", headers=AUTH,
                          files=[("files", ("notes.pdf", b"hello", "application/pdf"))])
    assert not_pdf.status_code == 400 and "isn't a PDF" in not_pdf.json()["detail"]

    excel_saved = ("payment_id,payment_date,payee,amount,currency,reference,method\n"
                   "PMT-0001,8/5/2026,PEBBLESTONE,1066.8,GBP,#4312,BACS\n").encode()
    bad_csv = client.post("/api/batches/T/payments", headers=AUTH,
                          files={"file": ("payments.csv", excel_saved, "text/csv")})
    assert bad_csv.status_code == 400 and "Excel" in bad_csv.json()["detail"]

    assert client.post("/api/batches", json={"name": "no spaces allowed", "as_of": "2026-10-31"},
                       headers=AUTH).status_code == 422


def test_unknown_things_are_404(client):
    assert client.get("/api/batches/NOPE").status_code == 404
    assert client.get("/api/batches/NOPE/exceptions").status_code == 404
    assert client.patch("/api/documents/999999", json={"number": "X"}, headers=AUTH).status_code == 404


def test_dashboard_with_no_batches(client):
    page = client.get("/")
    assert page.status_code == 200 and "No batches yet" in page.text


def test_dashboard_when_the_database_is_down():
    def broken():
        raise ConnectionError("database down")

    with TestClient(create_app(Settings(api_token=TOKEN), connect_fn=broken)) as down:
        assert down.get("/health").status_code == 503
        page = down.get("/")
        assert page.status_code == 200 and "database can" in page.text and "be reached" in page.text
