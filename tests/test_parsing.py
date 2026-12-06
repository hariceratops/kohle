"""Shared value parsers in `kohle/app/parsing.py`.

Design §8.2."""

from datetime import date
from decimal import Decimal

import pytest

from kohle.app.parsing import parse_date, parse_decimal, parse_effective_from
from kohle.domain.models import START


def test_each_parser_and_its_messages() -> None:
    assert parse_decimal("amount", "12.50").unwrap() == Decimal("12.50")
    assert str(parse_decimal("amount", "twelve").unwrap_err()) == "amount: 'twelve' is not a valid decimal"
    assert parse_decimal("amount", "twelve").unwrap_err().problem == "'twelve' is not a valid decimal"

    assert parse_date("from", "2026-03-01").unwrap() == date(2026, 3, 1)
    assert str(parse_date("from", "2026-13-01").unwrap_err()) == "from: '2026-13-01' is not a date YYYY-MM-DD"
    assert parse_date("to", "20260301").is_err
    assert parse_date("to", "").is_err

    assert parse_effective_from("from", "start").unwrap() == START
    assert parse_effective_from("from", "2026-03-01").unwrap() == date(2026, 3, 1)
    assert (
        parse_effective_from("from", "yesterday").unwrap_err().problem
        == "'yesterday' is not start or a date YYYY-MM-DD"
    )


def test_budget_range_defaults_and_refusals() -> None:
    # TODO: 1 January through today by default; end after today and start after end refused
    pytest.skip("scaffold")
