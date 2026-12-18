"""Draws synthetic invoices as PDFs in five supplier layouts, plus 'scanned' copies.

Text PDFs have a text layer that ordinary PDF tools can read. Scanned copies are
images only (slightly rotated, blurred and noisy), so reading them takes OCR or
a model that can see the page.
"""

from __future__ import annotations

import random
from io import BytesIO

from reportlab.lib.colors import Color, black, white
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.pdfgen.canvas import Canvas

from .catalog import CUSTOMER_ADDRESS, CUSTOMER_NAME
from .formatting import format_date, format_money, format_number
from .scenario import Document

GREY = Color(0.42, 0.42, 0.42)
LIGHT = Color(0.89, 0.89, 0.89)
RULE = Color(0.78, 0.78, 0.78)
NOTICE = "Synthetic test document generated for a reconciliation demo. Not a real invoice."


class _View:
    """One document's values, written the way its supplier prints them."""

    def __init__(self, doc: Document):
        self.doc = doc
        self.s = doc.supplier
        self.credit = doc.doc_type == "credit_note"

    def date(self, d) -> str:
        return format_date(d, self.s.date_style)

    def num(self, amount) -> str:
        return format_number(amount, self.s.number_style)

    def money(self, amount) -> str:
        return format_money(amount, self.s.currency, self.s.number_style, self.s.symbol_position)

    @property
    def title(self) -> str:
        return "CREDIT NOTE" if self.credit else "INVOICE"

    @property
    def number_label(self) -> str:
        return "Credit note no." if self.credit else "Invoice no."

    @property
    def tax_label(self) -> str:
        rate = f"{self.s.tax_rate.normalize():f}"
        if self.s.number_style == "eu":
            rate = rate.replace(".", ",")
        return f"{self.s.tax_label} {rate}%"

    @property
    def total_label(self) -> str:
        return "Total credit" if self.credit else "Total due"

    @property
    def terms_line(self) -> str:
        if self.credit:
            return "This credit note will be set against your account."
        return f"Payment terms: {self.s.terms_days} days. Please quote the invoice number with your payment."


def render_pdf(doc: Document) -> bytes:
    buf = BytesIO()
    width, height = A4 if doc.supplier.page_size == "A4" else LETTER
    c = Canvas(buf, pagesize=(width, height), invariant=1)
    view = _View(doc)
    c.setTitle(f"{view.title.title()} {doc.number}")
    c.setAuthor(doc.supplier.legal_name)
    LAYOUTS[doc.supplier.layout](c, view, width, height)
    c.setFillColor(GREY)
    c.setFont("Helvetica", 6.5)
    c.drawCentredString(width / 2, 22, NOTICE)
    c.showPage()
    c.save()
    return buf.getvalue()


def to_scanned(pdf_bytes: bytes, rng: random.Random, dpi: int = 150) -> bytes:
    """Turn a text PDF into an image-only PDF that looks like an office scan.

    Rotation, blur and contrast come from ``rng``; the speckle noise comes from
    Pillow's own generator, so scanned files differ byte-for-byte between runs.
    """
    import pypdfium2 as pdfium
    from PIL import Image, ImageChops, ImageEnhance, ImageFilter

    pdf = pdfium.PdfDocument(pdf_bytes)
    try:
        page = pdf[0]
        image = page.render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
        page.close()
    finally:
        pdf.close()

    image = image.rotate(rng.uniform(-1.4, 1.4), resample=Image.Resampling.BICUBIC, fillcolor=255)
    image = image.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.3, 0.7)))
    noise = Image.effect_noise(image.size, rng.uniform(8, 16))
    image = ImageChops.add(image, noise, scale=1.0, offset=-128)
    image = ImageEnhance.Contrast(image).enhance(rng.uniform(0.82, 0.95))

    out = BytesIO()
    image.save(out, format="PDF", resolution=dpi, quality=70)
    return out.getvalue()


# ----- drawing helpers ------------------------------------------------------

def _label(c: Canvas, x: float, y: float, text: str) -> None:
    c.setFillColor(GREY)
    c.setFont("Helvetica-Bold", 7.5)
    c.drawString(x, y, text)
    c.setFillColor(black)


def _dashed(c: Canvas, x0: float, x1: float, y: float) -> None:
    c.setStrokeColor(GREY)
    c.setLineWidth(0.6)
    c.setDash(2, 2)
    c.line(x0, y, x1, y)
    c.setDash()


def _table(c: Canvas, v: _View, x0: float, x1: float, top: float, *, font: str = "Helvetica",
           bold: str = "Helvetica-Bold", size: float = 9.5, header_fill: Color | None = None,
           header_color: Color = black, rules: bool = True, numbered: bool = False,
           headers: dict[str, str] | None = None) -> float:
    """Line-item table whose top edge is at ``top``. Returns the y of its bottom edge."""
    names = {"pos": "Pos.", "desc": "Description", "qty": "Qty", "unit": "Unit price", "amount": "Amount"}
    names.update(headers or {})
    width = x1 - x0
    cols = []
    if numbered:
        cols.append((names["pos"], 0.07 * width, "left", lambda i, li: str(i)))
    tail = [
        (names["qty"], 0.09 * width, "right", lambda i, li: str(li.quantity)),
        (names["unit"], 0.17 * width, "right", lambda i, li: v.num(li.unit_price)),
        (names["amount"], 0.18 * width, "right", lambda i, li: v.num(li.amount)),
    ]
    used = sum(col[1] for col in cols + tail)
    cols.append((names["desc"], width - used, "left", lambda i, li: li.description))
    cols.extend(tail)
    row_h = size + 9

    def row(y_top: float, values: list[str], font_name: str, color: Color) -> None:
        c.setFillColor(color)
        c.setFont(font_name, size)
        x, base = x0, y_top - row_h + 6
        for (_, w, align, _fn), text in zip(cols, values):
            if align == "left":
                c.drawString(x + 4, base, text)
            else:
                c.drawRightString(x + w - 4, base, text)
            x += w

    y = top
    if header_fill is not None:
        c.setFillColor(header_fill)
        c.rect(x0, y - row_h, width, row_h, stroke=0, fill=1)
    row(y, [col[0] for col in cols], bold, header_color)
    y -= row_h
    c.setStrokeColor(black)
    c.setLineWidth(0.6)
    c.line(x0, y, x1, y)
    for i, li in enumerate(v.doc.lines, 1):
        row(y, [col[3](i, li) for col in cols], font, black)
        y -= row_h
        if rules:
            c.setStrokeColor(RULE)
            c.setLineWidth(0.4)
            c.line(x0, y, x1, y)
    c.setFillColor(black)
    return y


def _totals(c: Canvas, rows: list[tuple[str, str]], x_label: float, x_value: float, y: float, *,
            font: str = "Helvetica", bold: str = "Helvetica-Bold", size: float = 9.5,
            rule: Color | None = None) -> float:
    """Subtotal / tax / total block below ``y``; the last row is bold. Returns the last baseline."""
    c.setFillColor(black)
    for i, (label, value) in enumerate(rows):
        last = i == len(rows) - 1
        if last and rule is not None:
            y -= 5
            c.setStrokeColor(rule)
            c.setLineWidth(0.8)
            c.line(x_label, y, x_value, y)
        y -= size + (10 if last else 7)
        c.setFont(bold if last else font, size + 1.5 if last else size)
        c.drawString(x_label, y, label)
        c.drawRightString(x_value, y, value)
    return y


# ----- layouts --------------------------------------------------------------

def _classic(c: Canvas, v: _View, W: float, H: float) -> None:
    """Supplier block top left, title and details top right, grey table header."""
    d, s, m = v.doc, v.s, 50
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(m, H - 60, s.legal_name)
    c.setFont("Helvetica", 9)
    y = H - 76
    for line in s.address:
        c.drawString(m, y, line)
        y -= 12
    c.drawString(m, y, f"{s.tax_id_label} {s.tax_id}")

    c.setFont("Helvetica-Bold", 22)
    c.drawRightString(W - m, H - 62, v.title)
    rows = [(v.number_label, d.number), ("Date", v.date(d.issue_date))]
    if d.due_date:
        rows.append(("Due date", v.date(d.due_date)))
    if d.related:
        rows.append(("Invoice ref.", d.related.number))
    if d.po_number:
        rows.append(("PO number", d.po_number))
    rows.append(("Account", s.customer_ref))
    y = H - 88
    for label, value in rows:
        c.setFont("Helvetica", 9)
        c.drawRightString(W - m - 110, y, f"{label}:")
        c.setFont("Helvetica-Bold", 9)
        c.drawRightString(W - m, y, value)
        y -= 13

    y = H - 195
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(m, y, "Bill to")
    c.setFont("Helvetica", 9.5)
    for line in (CUSTOMER_NAME, *CUSTOMER_ADDRESS):
        y -= 12
        c.drawString(m, y, line)

    y = _table(c, v, m, W - m, H - 280, header_fill=LIGHT)
    _totals(c, [("Subtotal", v.num(d.subtotal)), (v.tax_label, v.num(d.tax)),
                (f"{v.total_label} ({s.currency})", v.money(d.total))],
            W - m - 210, W - m, y - 6, rule=black)
    c.setFont("Helvetica", 8.5)
    c.drawString(m, 72, v.terms_line)


def _modern(c: Canvas, v: _View, W: float, H: float) -> None:
    """Coloured band, three-column summary with a big amount due, borderless table."""
    d, s, m = v.doc, v.s, 48
    accent = Color(*s.accent)
    band = 92
    c.setFillColor(accent)
    c.rect(0, H - band, W, band, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(m, H - 48, s.legal_name)
    c.setFont("Helvetica", 8.5)
    c.drawString(m, H - 64, "  |  ".join(s.address))
    c.setFont("Helvetica-Bold", 26)
    c.drawRightString(W - m, H - 56, v.title)

    top = H - band - 34
    col = (W - 2 * m) / 3
    x1, x2, x3 = m, m + col, m + 2 * col

    _label(c, x1, top, "BILLED TO")
    c.setFont("Helvetica", 9.5)
    y = top
    for line in (CUSTOMER_NAME, *CUSTOMER_ADDRESS):
        y -= 13
        c.drawString(x1, y, line)

    pairs = [("CREDIT NOTE NUMBER" if v.credit else "INVOICE NUMBER", d.number),
             ("DATE OF ISSUE", v.date(d.issue_date))]
    if d.due_date:
        pairs.append(("DUE DATE", v.date(d.due_date)))
    if d.related:
        pairs.append(("CREDITS INVOICE", d.related.number))
    y2 = top
    for label, value in pairs:
        _label(c, x2, y2, label)
        c.setFont("Helvetica", 10)
        c.drawString(x2, y2 - 13, value)
        y2 -= 32

    _label(c, x3, top, "CREDIT TOTAL" if v.credit else f"AMOUNT DUE ({s.currency})")
    c.setFont("Helvetica-Bold", 19)
    c.setFillColor(accent)
    c.drawString(x3, top - 24, v.money(d.total))
    y3 = top - 52
    extra = [("ACCOUNT", s.customer_ref)]
    if d.po_number:
        extra.insert(0, ("PURCHASE ORDER", d.po_number))
    for label, value in extra:
        _label(c, x3, y3, label)
        c.setFont("Helvetica", 10)
        c.drawString(x3, y3 - 13, value)
        y3 -= 32

    table_top = min(y, y2, y3) - 12
    y = _table(c, v, m, W - m, table_top, header_color=accent, headers={"unit": "Rate"})
    _totals(c, [("Subtotal", v.money(d.subtotal)), (v.tax_label, v.money(d.tax)),
                (v.total_label, v.money(d.total))],
            W - m - 220, W - m, y - 6, rule=accent)
    c.setFillColor(GREY)
    c.setFont("Helvetica", 8.5)
    c.drawString(m, 84, f"{s.tax_id_label}: {s.tax_id}")
    c.drawString(m, 72, v.terms_line)


def _minimal(c: Canvas, v: _View, W: float, H: float) -> None:
    """Typewriter style: no table grid, label: value lines, qty x price = amount."""
    d, s, m = v.doc, v.s, 56
    c.setFillColor(black)
    c.setStrokeColor(black)
    c.setFont("Courier-Bold", 13)
    c.drawString(m, H - 64, s.legal_name.upper())
    c.setFont("Courier", 8.5)
    c.drawString(m, H - 78, ", ".join(s.address))
    c.drawString(m, H - 90, f"{s.tax_id_label} {s.tax_id}")
    c.setLineWidth(0.8)
    c.line(m, H - 100, W - m, H - 100)

    y = H - 126
    c.setFont("Courier-Bold", 12)
    c.drawString(m, y, f"{v.title} {d.number}")
    c.setFont("Courier", 9.5)
    info = [("Date", v.date(d.issue_date))]
    if d.due_date:
        info.append(("Due", v.date(d.due_date)))
    if d.related:
        info.append(("Against", d.related.number))
    if d.po_number:
        info.append(("Your PO", d.po_number))
    info.append(("Account", s.customer_ref))
    info.append(("To", f"{CUSTOMER_NAME}, {CUSTOMER_ADDRESS[0]}, {CUSTOMER_ADDRESS[1]}"))
    for label, value in info:
        y -= 14
        c.drawString(m, y, f"{label + ':':<10}{value}")

    y -= 12
    c.line(m, y, W - m, y)
    for li in d.lines:
        y -= 16
        c.drawString(m, y, li.description)
        c.drawRightString(W - m, y, f"{li.quantity} x {v.num(li.unit_price)} = {v.num(li.amount)}")
    y -= 10
    c.line(m, y, W - m, y)
    for label, value, strong in (("Net", v.num(d.subtotal), False),
                                 (v.tax_label, v.num(d.tax), False),
                                 ("TOTAL", v.money(d.total), True)):
        y -= 15
        c.setFont("Courier-Bold" if strong else "Courier", 10.5 if strong else 9.5)
        c.drawRightString(W - m - 160, y, label)
        c.drawRightString(W - m, y, value)
    c.setFont("Courier", 9)
    c.drawString(m, y - 36, v.terms_line)


def _compact(c: Canvas, v: _View, W: float, H: float) -> None:
    """Narrow, centred, receipt-like column."""
    d, s = v.doc, v.s
    w = 300
    x0, x1, cx = (W - w) / 2, (W + w) / 2, W / 2
    c.setFillColor(Color(*s.accent))
    c.setFont("Helvetica-Bold", 15)
    c.drawCentredString(cx, H - 70, s.legal_name)
    c.setFillColor(black)
    c.setFont("Helvetica", 8.5)
    y = H - 85
    for line in s.address:
        c.drawCentredString(cx, y, line)
        y -= 11
    c.drawCentredString(cx, y, f"{s.tax_id_label} {s.tax_id}")

    y -= 26
    c.setFont("Helvetica-Bold", 12)
    c.drawCentredString(cx, y, "CREDIT NOTE" if v.credit else "TAX INVOICE")
    y -= 6
    rows = [("Number", d.number), ("Date", v.date(d.issue_date))]
    if d.due_date:
        rows.append(("Payment due", v.date(d.due_date)))
    if d.related:
        rows.append(("For invoice", d.related.number))
    rows.append(("Customer", CUSTOMER_NAME))
    rows.append(("Account", s.customer_ref))
    if d.po_number:
        rows.append(("PO", d.po_number))
    c.setFont("Helvetica", 9)
    for label, value in rows:
        y -= 13
        c.drawString(x0, y, label)
        c.drawRightString(x1, y, value)

    y -= 10
    _dashed(c, x0, x1, y)
    for li in d.lines:
        y -= 14
        c.setFont("Helvetica", 9)
        c.drawString(x0, y, li.description)
        y -= 12
        c.setFillColor(GREY)
        c.drawString(x0 + 10, y, f"{li.quantity} @ {v.num(li.unit_price)}")
        c.setFillColor(black)
        c.drawRightString(x1, y, v.num(li.amount))
    y -= 10
    _dashed(c, x0, x1, y)
    y = _totals(c, [("Subtotal", v.num(d.subtotal)), (v.tax_label, v.num(d.tax)),
                    ("TOTAL", v.money(d.total))], x0, x1, y, size=9)
    c.setFont("Helvetica", 8.5)
    c.drawCentredString(cx, y - 30, v.terms_line if v.credit else f"Payment due within {s.terms_days} days")
    c.drawCentredString(cx, y - 42, "Thank you for your business")


def _european(c: Canvas, v: _View, W: float, H: float) -> None:
    """Window-envelope letter: sender line, address block, info block, numbered positions."""
    d, s, m = v.doc, v.s, 57
    c.setFillColor(Color(*s.accent))
    c.setFont("Times-Bold", 17)
    c.drawRightString(W - m, H - 62, s.legal_name)
    c.setFillColor(black)
    c.setFont("Times-Roman", 9)
    y = H - 77
    for line in s.address:
        c.drawRightString(W - m, y, line)
        y -= 11

    y = H - 160
    sender = " · ".join((s.legal_name, *s.address[:2]))
    c.setFont("Times-Roman", 7)
    c.drawString(m, y, sender)
    c.setStrokeColor(black)
    c.setLineWidth(0.4)
    c.line(m, y - 2, m + c.stringWidth(sender, "Times-Roman", 7), y - 2)
    c.setFont("Times-Roman", 10.5)
    for line in (CUSTOMER_NAME, *CUSTOMER_ADDRESS):
        y -= 14
        c.drawString(m, y, line)

    info = [(v.number_label.capitalize(), d.number), ("Date", v.date(d.issue_date)),
            ("Customer no.", s.customer_ref)]
    if d.due_date:
        info.append(("Due date", v.date(d.due_date)))
    if d.po_number:
        info.append(("Your order", d.po_number))
    if d.related:
        info.append(("Re invoice", d.related.number))
    y2 = H - 160
    c.setFont("Times-Roman", 9.5)
    for label, value in info:
        c.drawString(W - m - 190, y2, label)
        c.drawRightString(W - m, y2, value)
        y2 -= 13

    y = H - 300
    c.setFont("Times-Bold", 14)
    c.drawString(m, y, f"{'Credit note' if v.credit else 'Invoice'} {d.number}")
    y -= 18
    c.setFont("Times-Roman", 10)
    c.drawString(m, y, "We credit your account as follows:" if v.credit
                 else "For our goods and services we invoice you as follows:")
    y = _table(c, v, m, W - m, y - 12, font="Times-Roman", bold="Times-Bold", size=10,
               numbered=True, rules=False, headers={"amount": f"Total {s.currency}"})
    c.setStrokeColor(black)
    c.setLineWidth(0.6)
    c.line(m, y, W - m, y)
    y = _totals(c, [("Net amount", v.num(d.subtotal)), (v.tax_label, v.num(d.tax)),
                    ("Total amount", v.money(d.total))],
                W - m - 220, W - m, y - 4, font="Times-Roman", bold="Times-Bold", size=10, rule=black)
    c.setFont("Times-Roman", 10)
    c.drawString(m, y - 30, "This amount will be set against your account." if v.credit
                 else f"Payable within {s.terms_days} days of the invoice date without deduction.")

    c.setStrokeColor(RULE)
    c.line(m, 74, W - m, 74)
    c.setFillColor(GREY)
    c.setFont("Times-Roman", 7.5)
    third = (W - 2 * m) / 3
    columns = [
        [s.legal_name, *s.address],
        [f"{s.tax_id_label} {s.tax_id}", f"Registered office: {s.address[1]}"],
        ["Bank details are held on file", "Please quote the invoice number"],
    ]
    for i, lines in enumerate(columns):
        yy = 62
        for text in lines:
            c.drawString(m + i * third, yy, text)
            yy -= 9


LAYOUTS = {
    "classic": _classic,
    "modern": _modern,
    "minimal": _minimal,
    "compact": _compact,
    "european": _european,
}
