"""Reads invoice fields with Claude, which also handles scans and unfamiliar layouts.

Each PDF goes to the Claude API as a document. The answer comes back as JSON that
matches ``InvoiceFields`` (structured outputs), so there's no free text to parse.
Nothing here runs unless you choose the Claude reader. Results are cached by file
hash (see ``pipeline.py``), so the same PDF is never paid for twice.

The model defaults to Claude Haiku 5.5, the cheapest current model, because the
project runs on a near-zero budget. Set RECON_CLAUDE_MODEL to use another one.
"""

from __future__ import annotations

import base64
import os
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .model import Extraction

DEFAULT_MODEL = "claude-haiku-5-5"
MODEL_ENV = "RECON_CLAUDE_MODEL"
MAX_TOKENS = 8192

SYSTEM_PROMPT = """\
You read supplier invoices and credit notes for an accounts payable team and \
return their key fields exactly as the document shows them.

- supplier_name is the company that issued the document, not the customer it is addressed to.
- Dates: return YYYY-MM-DD. Work out the date style from the supplier's country. US suppliers \
write the month first (10/03/2026 is 3 October 2026); UK and European suppliers write the day \
first (10/03/2026 is 10 March 2026).
- Amounts: return plain decimals with a dot and no thousands separators, e.g. "1234.56". \
European documents write 1.234,56 for 1234.56.
- subtotal is the amount before tax, tax is the VAT or sales tax amount, total is the amount \
due. Return a credit note's amounts as printed, without a minus sign.
- currency is the ISO code, such as GBP, EUR or USD.
- Use null for anything the document doesn't show. Don't calculate or guess missing values."""


class InvoiceFields(BaseModel):
    """The JSON shape Claude must return."""

    model_config = ConfigDict(extra="forbid")

    doc_type: Literal["invoice", "credit_note"] = Field(description="Invoice or credit note")
    supplier_name: str | None = Field(description="Company that issued the document")
    supplier_tax_id: str | None = Field(description="Supplier's VAT or tax number as printed")
    number: str | None = Field(description="Invoice or credit note number exactly as printed")
    issue_date: str | None = Field(description="Issue date, YYYY-MM-DD")
    due_date: str | None = Field(description="Payment due date, YYYY-MM-DD; null if not shown")
    currency: str | None = Field(description="ISO currency code")
    po_number: str | None = Field(description="Customer purchase order number, if shown")
    related_invoice_number: str | None = Field(
        description="For a credit note: the number of the invoice it credits")
    subtotal: str | None = Field(description="Amount before tax, e.g. 1234.56")
    tax: str | None = Field(description="Tax amount, e.g. 246.91; 0.00 if the document shows no tax")
    total: str | None = Field(description="Total amount, e.g. 1481.47")


def fields_to_extraction(found: InvoiceFields, result: Extraction) -> Extraction:
    """Copy Claude's answer into ``result``, turning text into dates and amounts."""
    result.doc_type = found.doc_type
    for name in ("supplier_name", "supplier_tax_id", "number", "po_number", "related_invoice_number"):
        value = getattr(found, name)
        setattr(result, name, value.strip() if value and value.strip() else None)
    result.currency = found.currency.strip().upper() if found.currency else None
    for name in ("issue_date", "due_date"):
        value = getattr(found, name)
        if value:
            try:
                setattr(result, name, date.fromisoformat(value.strip()))
            except ValueError:
                result.problems.append(f"Claude returned an unreadable {name}: {value!r}")
    for name in ("subtotal", "tax", "total"):
        value = getattr(found, name)
        if value:
            try:
                setattr(result, name, Decimal(value.strip()).quantize(Decimal("0.01")))
            except InvalidOperation:
                result.problems.append(f"Claude returned an unreadable {name}: {value!r}")
    return result


class ClaudeReader:
    def __init__(self, client=None, model: str | None = None, effort: str = "low"):
        self._client = client
        self.model = model or os.environ.get(MODEL_ENV) or DEFAULT_MODEL
        self.effort = effort
        self.name = f"claude:{self.model}"

    @property
    def client(self):
        if self._client is None:
            import anthropic

            # Credentials come from ANTHROPIC_API_KEY or an `ant auth login` profile.
            self._client = anthropic.Anthropic()
        return self._client

    def read(self, pdf_bytes: bytes, filename: str) -> Extraction:
        import anthropic

        result = Extraction(file=filename, source=self.name)
        try:
            response = self.client.messages.parse(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT,
                output_config={"effort": self.effort},
                output_format=InvoiceFields,
                messages=[{
                    "role": "user",
                    "content": [
                        {
                            "type": "document",
                            "source": {
                                "type": "base64",
                                "media_type": "application/pdf",
                                "data": base64.standard_b64encode(pdf_bytes).decode("ascii"),
                            },
                        },
                        {"type": "text", "text": "Read this document."},
                    ],
                }],
            )
        except anthropic.RateLimitError:
            return self._temporary(result, "The Claude API rate limit was reached")
        except anthropic.InternalServerError:
            return self._temporary(result, "The Claude API was unavailable or overloaded")
        except anthropic.APIConnectionError:
            return self._temporary(result, "Couldn't reach the Claude API")
        except ValueError:   # the answer didn't match InvoiceFields
            result.problems.append("Claude's answer couldn't be read as invoice fields")
            return result
        # Authentication, credit and bad-request errors are not caught: they affect
        # every document, so the command line reports them once and stops.

        usage = response.usage
        result.usage = {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}
        if response.stop_reason == "refusal":
            result.problems.append("Claude declined to read this document")
            return result
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            result.problems.append("Claude's answer was cut off or empty")
            return result
        return fields_to_extraction(response.parsed_output, result)

    @staticmethod
    def _temporary(result: Extraction, reason: str) -> Extraction:
        result.problems.append(f"{reason}; read this document again later")
        result.retry = True
        return result
