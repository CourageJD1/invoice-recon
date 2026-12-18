from datetime import date
from decimal import Decimal

import pytest

from recon.datagen.formatting import format_date, format_money, format_number

DAY = date(2026, 3, 7)


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ("dmy_slash", "07/03/2026"),
        ("mdy_slash", "03/07/2026"),
        ("dmy_dot", "07.03.2026"),
        ("dmy_dash", "07-03-2026"),
        ("dmy_short", "07/03/26"),
        ("d_month_y", "7 March 2026"),
        ("d_mon_y", "07 Mar 2026"),
        ("d-mon-y", "07-Mar-2026"),
        ("mon_d_y", "Mar 7, 2026"),
        ("iso", "2026-03-07"),
    ],
)
def test_date_styles(style, expected):
    assert format_date(DAY, style) == expected


def test_number_styles():
    assert format_number(Decimal("1234567.5"), "uk") == "1,234,567.50"
    assert format_number(Decimal("1234567.5"), "eu") == "1.234.567,50"
    assert format_number(Decimal("-12.3"), "uk") == "-12.30"
    assert format_number(Decimal("0.05"), "eu") == "0,05"


def test_money_positions():
    assert format_money(Decimal("1480.8"), "GBP", "uk", "prefix") == "£1,480.80"
    assert format_money(Decimal("1480.8"), "EUR", "eu", "suffix") == "1.480,80 €"
    assert format_money(Decimal("1480.8"), "EUR", "eu", "prefix_space") == "€ 1.480,80"
    assert format_money(Decimal("1480.8"), "GBP", "uk", "code") == "GBP 1,480.80"


def test_unknown_styles_raise():
    with pytest.raises(ValueError):
        format_date(DAY, "nope")
    with pytest.raises(ValueError):
        format_number(Decimal("1"), "nope")
    with pytest.raises(ValueError):
        format_money(Decimal("1"), "GBP", "uk", "nope")
