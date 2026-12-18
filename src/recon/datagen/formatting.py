"""Dates and amounts written the way different suppliers print them."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)

CURRENCY_SYMBOLS = {"GBP": "£", "EUR": "€", "USD": "$"}


def format_date(d: date, style: str) -> str:
    month = MONTHS[d.month - 1]
    match style:
        case "dmy_slash":      # 03/10/2026 (UK)
            return f"{d.day:02d}/{d.month:02d}/{d.year}"
        case "mdy_slash":      # 10/03/2026 (US): same digits, different meaning
            return f"{d.month:02d}/{d.day:02d}/{d.year}"
        case "dmy_dot":        # 03.10.2026
            return f"{d.day:02d}.{d.month:02d}.{d.year}"
        case "dmy_dash":       # 03-10-2026
            return f"{d.day:02d}-{d.month:02d}-{d.year}"
        case "dmy_short":      # 03/10/26
            return f"{d.day:02d}/{d.month:02d}/{d.year % 100:02d}"
        case "d_month_y":      # 3 October 2026
            return f"{d.day} {month} {d.year}"
        case "d_mon_y":        # 03 Oct 2026
            return f"{d.day:02d} {month[:3]} {d.year}"
        case "d-mon-y":        # 03-Oct-2026
            return f"{d.day:02d}-{month[:3]}-{d.year}"
        case "mon_d_y":        # Oct 3, 2026
            return f"{month[:3]} {d.day}, {d.year}"
        case "iso":
            return d.isoformat()
    raise ValueError(f"unknown date style: {style!r}")


def format_number(amount: Decimal, style: str) -> str:
    """1234.5 -> '1,234.50' (uk) or '1.234,50' (eu)."""
    value = Decimal(amount).quantize(Decimal("0.01"))
    sign = "-" if value < 0 else ""
    whole, cents = f"{abs(value):.2f}".split(".")
    grouped = f"{int(whole):,}"
    if style == "uk":
        return f"{sign}{grouped}.{cents}"
    if style == "eu":
        return f"{sign}{grouped.replace(',', '.')},{cents}"
    raise ValueError(f"unknown number style: {style!r}")


def format_money(amount: Decimal, currency: str, number_style: str, position: str) -> str:
    number = format_number(amount, number_style)
    symbol = CURRENCY_SYMBOLS[currency]
    match position:
        case "prefix":         # £1,234.50
            return f"{symbol}{number}"
        case "prefix_space":   # € 1.234,50
            return f"{symbol} {number}"
        case "suffix":         # 1.234,50 €
            return f"{number} {symbol}"
        case "code":           # GBP 1,234.50
            return f"{currency} {number}"
    raise ValueError(f"unknown symbol position: {position!r}")
