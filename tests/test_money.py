from decimal import Decimal

import pytest

from app.services.money import format_inr, format_percent


@pytest.mark.parametrize(
    "value, expected",
    [
        ("0", "\u20b90.00"),
        ("5", "\u20b95.00"),
        ("999", "\u20b9999.00"),
        ("1000", "\u20b91,000.00"),
        ("12345", "\u20b912,345.00"),
        ("123456", "\u20b91,23,456.00"),
        ("1234567.8", "\u20b912,34,567.80"),
        ("10.005", "\u20b910.01"),  # half-up rounding
        ("-1234.5", "-\u20b91,234.50"),
        ("9999999999.99", "\u20b99,99,99,99,999.99"),
    ],
)
def test_format_inr_uses_indian_grouping(value, expected):
    assert format_inr(Decimal(value)) == expected


def test_format_inr_handles_none():
    assert format_inr(None) == ""


@pytest.mark.parametrize(
    "value, expected",
    [
        ("0.00", "0%"),
        ("5.00", "5%"),
        ("18.00", "18%"),
        ("40.00", "40%"),
        ("1.50", "1.5%"),
        ("0.25", "0.25%"),
    ],
)
def test_format_percent_drops_trailing_zeros(value, expected):
    assert format_percent(Decimal(value)) == expected