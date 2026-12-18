"""The web service: upload documents and payments, run matching, read results, correct documents.

Reading is open. Every change needs ``Authorization: Bearer <RECON_API_TOKEN>``; without
a token configured, the service is read-only.
"""

# No `from __future__ import annotations` here: FastAPI has to see the dependency
# types (defined inside create_app) as real objects, not strings.
import hmac
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field

from recon import __version__
from recon.db import connect, migrate
from recon.db import store
from recon.extract.pipeline import file_digest, read_document
from recon.extract.validate import validate
from recon.match.payments import parse_payments_csv

from . import queries
from .demo import ensure_demo_batch
from .settings import Settings

log = logging.getLogger("uvicorn.error.recon")   # shows in uvicorn's (and Render's) log

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_CSV_BYTES = 5 * 1024 * 1024
NAME_PATTERN = r"^[A-Za-z0-9_-]{1,40}$"
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


class NewBatch(BaseModel):
    name: str = Field(pattern=NAME_PATTERN, description="Short name, e.g. 2026-12 or A")
    as_of: date = Field(description="Statement date: invoices due before it are overdue")


class DocumentFix(BaseModel):
    """A reviewer's corrections. Only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")

    doc_type: Literal["invoice", "credit_note"] | None = None
    supplier_name: str | None = None
    supplier_tax_id: str | None = None
    number: str | None = None
    issue_date: date | None = None
    due_date: date | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    po_number: str | None = None
    related_invoice_number: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None


def create_app(settings: Settings | None = None, connect_fn: Callable | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    connect_fn = connect_fn or (lambda: connect(settings.database_url))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            with connect_fn() as conn:
                applied = migrate(conn)
                if applied:
                    log.info("Applied migrations: %s", ", ".join(applied))
                if settings.demo_batch:
                    ensure_demo_batch(conn, settings.demo_batch)
        except Exception as err:   # still serve the dashboard and /health, which report the problem
            log.error("Database setup failed at startup: %s", err)
        yield

    app = FastAPI(
        title="Invoice reconciliation",
        version=__version__,
        description="Upload supplier invoices and a bank payments export, match them, and see the problems.",
        lifespan=lifespan,
    )

    def db():
        with connect_fn() as conn:
            yield conn

    Conn = Annotated[object, Depends(db)]

    def require_token(authorization: Annotated[str | None, Header()] = None) -> None:
        if not settings.api_token:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Changes are switched off on this server: RECON_API_TOKEN isn't set.")
        expected = f"Bearer {settings.api_token}".encode()
        if authorization is None or not hmac.compare_digest(authorization.encode(), expected):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or wrong API token.",
                                headers={"WWW-Authenticate": "Bearer"})

    changes = [Depends(require_token)]

    def batch_or_404(conn, name: str) -> tuple[int, date]:
        found = store.find_batch(conn, name)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"There's no batch called {name}.")
        return found

    # ----- reading ------------------------------------------------------------------

    @app.get("/health", tags=["service"])
    def health():
        try:
            with connect_fn() as conn:
                conn.execute("SELECT 1")
        except Exception:
            return JSONResponse({"status": "degraded", "database": "unreachable"}, status_code=503)
        return {"status": "ok", "database": "ok", "version": __version__,
                "changes_enabled": bool(settings.api_token), "reader": settings.reader_name}

    @app.get("/api/batches", tags=["read"])
    def list_batches(conn: Conn):
        return queries.list_batches(conn)

    @app.get("/api/batches/{name}", tags=["read"])
    def batch_summary(name: str, conn: Conn):
        summary = queries.batch_summary(conn, name)
        if summary is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"There's no batch called {name}.")
        return summary

    @app.get("/api/batches/{name}/exceptions", tags=["read"])
    def list_exceptions(name: str, conn: Conn, flag: str | None = None):
        batch_or_404(conn, name)
        return queries.exceptions(conn, name, flag)

    @app.get("/api/batches/{name}/documents", tags=["read"])
    def list_documents(name: str, conn: Conn, outcome: str | None = None):
        batch_or_404(conn, name)
        return queries.documents(conn, name, outcome)

    @app.get("/api/batches/{name}/payments", tags=["read"])
    def list_payments(name: str, conn: Conn, outcome: str | None = None):
        batch_or_404(conn, name)
        return queries.payments(conn, name, outcome)

    # ----- changing (token required) --------------------------------------------------

    @app.post("/api/batches", tags=["change"], dependencies=changes, status_code=status.HTTP_201_CREATED)
    def create_batch(batch: NewBatch, conn: Conn):
        batch_id = store.save_batch(conn, batch.name, batch.as_of)
        conn.commit()
        return {"id": batch_id, "name": batch.name, "as_of": batch.as_of.isoformat()}

    @app.post("/api/batches/{name}/documents", tags=["change"], dependencies=changes,
              status_code=status.HTTP_201_CREATED)
    def upload_documents(name: str, files: Annotated[list[UploadFile], File()], conn: Conn):
        batch_id, _ = batch_or_404(conn, name)
        uploads = []
        for upload in files:
            data = upload.file.read(MAX_PDF_BYTES + 1)
            filename = Path(upload.filename or "upload.pdf").name
            if len(data) > MAX_PDF_BYTES:
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"{filename} is over 10 MB.")
            if not data.startswith(b"%PDF"):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{filename} isn't a PDF.")
            uploads.append((filename, data))
        reader, cache = settings.reader(), settings.cache()
        read = [(read_document(data, filename, reader, cache), file_digest(data)) for filename, data in uploads]
        ids = store.save_documents(conn, batch_id, read)
        conn.commit()
        return [{"id": ids[e.file], "file": e.file, "status": e.status, "problems": e.problems} for e, _ in read]

    @app.post("/api/batches/{name}/payments", tags=["change"], dependencies=changes,
              status_code=status.HTTP_201_CREATED)
    def upload_payments(name: str, file: Annotated[UploadFile, File()], conn: Conn):
        batch_id, _ = batch_or_404(conn, name)
        data = file.file.read(MAX_CSV_BYTES + 1)
        if len(data) > MAX_CSV_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The payments file is over 5 MB.")
        try:
            rows = parse_payments_csv(data.decode("utf-8-sig"))
        except UnicodeDecodeError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "The payments file isn't UTF-8 text.") from None
        except ValueError as err:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err)) from None
        ids = store.save_payments(conn, batch_id, rows)
        conn.commit()
        return {"saved": len(ids)}

    @app.post("/api/batches/{name}/match", tags=["change"], dependencies=changes)
    def run_matching(name: str, conn: Conn,
                     as_of: Annotated[date | None, Query(description="Statement date; defaults to the batch's")] = None):
        batch_id, stored_as_of = batch_or_404(conn, name)
        store.match_batch(conn, batch_id, as_of or stored_as_of)
        return queries.batch_summary(conn, name)

    @app.post("/api/match", tags=["change"], dependencies=changes)
    def match_all(conn: Conn,
                  as_of: Annotated[date | None, Query(description="Statement date for every batch; "
                                                                  "defaults to each batch's own")] = None):
        """Match every batch again. The daily job calls this."""
        results = []
        for batch in queries.list_batches(conn):
            batch_id, stored_as_of = store.find_batch(conn, batch["name"])
            run_id, result = store.match_batch(conn, batch_id, as_of or stored_as_of)
            results.append({"batch": batch["name"], "run": run_id, "flags": len(result.flags)})
        return results

    @app.patch("/api/documents/{document_id}", tags=["change"], dependencies=changes)
    def correct_document(document_id: int, fix: DocumentFix, conn: Conn):
        extraction = store.load_extraction(conn, document_id)
        if extraction is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"There's no document {document_id}.")
        for field in fix.model_fields_set:
            setattr(extraction, field, getattr(fix, field))
        if extraction.currency:
            extraction.currency = extraction.currency.upper()
        extraction.problems = []
        if not extraction.source.endswith("+review"):
            extraction.source += "+review"
        validate(extraction)
        store.update_document(conn, document_id, extraction)
        conn.commit()
        return {"id": document_id, "status": extraction.status, "problems": extraction.problems,
                "next": "Run matching again to use the corrected fields."}

    # ----- dashboard ------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def dashboard(request: Request, batch: str | None = None):
        context = {"batches": [], "current": None, "summary": None, "exceptions": [], "review": [],
                   "problems": [], "error": None, "labels": queries.FLAG_LABELS}
        try:
            with connect_fn() as conn:
                context["batches"] = queries.list_batches(conn)
                names = [b["name"] for b in context["batches"]]
                current = batch if batch in names else (names[0] if names else None)
                if current:
                    summary = queries.batch_summary(conn, current)
                    top = max(summary["problems"].values(), default=0)
                    context.update(
                        current=current,
                        summary=summary,
                        exceptions=queries.exceptions(conn, current),
                        review=queries.needs_review(conn, current),
                        problems=[{"flag": flag, "label": queries.FLAG_LABELS.get(flag, flag), "count": count,
                                   "width": round(100 * count / top, 1) if top else 0}
                                  for flag, count in summary["problems"].items()],
                    )
        except Exception as err:
            log.error("Dashboard couldn't read the database: %s", err)
            context["error"] = "The database can't be reached right now."
        return TEMPLATES.TemplateResponse(request, "dashboard.html", context)

    return app


app = create_app()
