"""Shared value parsers in `kohle/app/parsing.py`.

Design §8.2."""

from datetime import date
from decimal import Decimal

from kohle.app.parsing import (
    budget_range,
    history_range,
    parse_date,
    parse_decimal,
    parse_effective_from,
    parse_path,
    spending_range,
)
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
    today = date(2026, 2, 12)
    assert budget_range(None, None, today).unwrap() == (date(2026, 1, 1), today)
    assert budget_range(None, date(2025, 6, 30), today).unwrap() == (date(2025, 1, 1), date(2025, 6, 30))
    assert budget_range(date(2025, 12, 15), None, today).unwrap() == (date(2025, 12, 15), today)
    assert budget_range(today, today, today).unwrap() == (today, today)

    future = budget_range(None, date(2026, 2, 13), today).unwrap_err()
    assert (future.field, future.problem) == ("to", "2026-02-13 is after today")
    assert str(future) == "to: 2026-02-13 is after today"

    reversed_ = budget_range(date(2026, 2, 2), date(2026, 2, 1), today).unwrap_err()
    assert (reversed_.field, reversed_.problem) == ("from", "2026-02-02 is after the last date 2026-02-01")
    assert str(reversed_) == "from: 2026-02-02 is after the last date 2026-02-01"


def test_parse_path_trims_expands_and_refuses_empty(monkeypatch) -> None:
    monkeypatch.setenv("HOME", "/home/someone")

    assert parse_path("file", "  statement.csv ").unwrap() == "statement.csv"
    assert parse_path("file", "~/s.csv").unwrap() == "/home/someone/s.csv"
    assert str(parse_path("file", "  ").unwrap_err()) == "file: '  ' is not a file path"


def test_spending_range_defaults_to_thirty_days_ending_the_end() -> None:
    today = date(2026, 2, 12)
    assert spending_range(None, None, today).unwrap() == (date(2026, 1, 14), today)
    assert spending_range(None, date(2026, 1, 31), today).unwrap() == (date(2026, 1, 2), date(2026, 1, 31))
    assert spending_range(date(2025, 12, 15), None, today).unwrap() == (date(2025, 12, 15), today)
    assert spending_range(today, today, today).unwrap() == (today, today)


def test_spending_range_refusals_are_budgets() -> None:
    today = date(2026, 2, 12)
    future = spending_range(None, date(2026, 2, 13), today).unwrap_err()
    assert (future.field, future.problem) == ("to", "2026-02-13 is after today")
    reversed_ = spending_range(date(2026, 2, 2), date(2026, 2, 1), today).unwrap_err()
    assert (reversed_.field, reversed_.problem) == ("from", "2026-02-02 is after the last date 2026-02-01")
    assert budget_range(None, date(2026, 2, 13), today).unwrap_err() == future


def test_history_range_keeps_an_open_start_and_defaults_the_end_to_today() -> None:
    today = date(2026, 2, 12)
    assert history_range(None, None, today).unwrap() == (None, today)
    assert history_range(None, date(2025, 6, 30), today).unwrap() == (None, date(2025, 6, 30))
    assert history_range(date(2025, 12, 15), None, today).unwrap() == (date(2025, 12, 15), today)
    assert history_range(today, today, today).unwrap() == (today, today)


def test_history_range_refusals_are_budgets() -> None:
    today = date(2026, 2, 12)
    future = history_range(None, date(2026, 2, 13), today).unwrap_err()
    assert (future.field, future.problem) == ("to", "2026-02-13 is after today")
    reversed_ = history_range(date(2026, 2, 2), date(2026, 2, 1), today).unwrap_err()
    assert (reversed_.field, reversed_.problem) == ("from", "2026-02-02 is after the last date 2026-02-01")
    assert budget_range(None, date(2026, 2, 13), today).unwrap_err() == future
