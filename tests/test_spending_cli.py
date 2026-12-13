"""Layer 2 — `kohle-cli report spending` over a real SQLite ledger. Design `dev/design/tui-graphs.md` §2.4, §9."""

from datetime import date

import pytest
from click.testing import CliRunner
from sqlalchemy import func, select

from kohle.app.cli.cli import cli
from kohle.domain.models import Operation, OperationGroup


def _run(session_factory, *args: str):
    return CliRunner().invoke(cli, list(args), obj=session_factory)


def _pin_today(monkeypatch: pytest.MonkeyPatch, pinned: date) -> None:
    class PinnedDate(date):
        @classmethod
        def today(cls) -> "PinnedDate":
            return cls(pinned.year, pinned.month, pinned.day)

    monkeypatch.setattr("kohle.app.cli.cli.date", PinnedDate)


def _ledger(session_factory) -> None:
    for args in (
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Unclassified Expense"],
        ["account", "add", "Food"],
        ["account", "add", "Groceries", "--parent", "Food"],
        ["account", "add", "Restaurants", "--parent", "Food"],
        ["account", "add", "Rent"],
        ["account", "add", "Gifts"],
        ["account", "add", "Cash", "--type", "asset"],
        ["account", "add", "Anna", "--parent", "People"],
    ):
        assert _run(session_factory, *args).exit_code == 0
    for day, amount, account, refund in (
        ("2026-06-03", "450", "Groceries", False),
        ("2026-06-05", "150", "Restaurants", False),
        ("2026-06-01", "600", "Rent", False),
        ("2026-06-09", "24.56", "Unclassified Expense", False),
        ("2026-06-10", "10", "Gifts", True),
        ("2026-06-11", "99", "Anna", False),
        ("2026-07-01", "5", "Rent", False),
    ):
        sides = ("--from", account, "--to", "Cash") if refund else ("--from", "Cash", "--to", account)
        assert _run(session_factory, "record", day, "x", amount, *sides).exit_code == 0


def _count(session_factory, model) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(model))


def test_the_tree_with_shares_and_a_closing_total(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _pin_today(monkeypatch, date(2026, 7, 15))

    result = _run(session_factory, "report", "spending", "--from", "2026-06-01", "--to", "2026-06-30")

    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        "account                 spent  share",
        "--------------------  -------  -------",
        "Food/                  600.00  49.0%",
        "|- Groceries           450.00  75.0%",
        "|- Restaurants         150.00  25.0%",
        "Rent                   600.00  49.0%",
        "Unclassified Expense    24.56  2.0%",
        "Gifts                  -10.00  -",
        "Net spending 1214.56, 2026-06-01 to 2026-06-30",
    ]


def test_the_default_is_thirty_days_ending_today(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _pin_today(monkeypatch, date(2026, 7, 1))

    result = _run(session_factory, "report", "spending")

    assert result.output.splitlines()[-1] == "Net spending 619.56, 2026-06-02 to 2026-07-01"


def test_to_alone_gives_thirty_days_ending_there(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _pin_today(monkeypatch, date(2026, 7, 15))

    result = _run(session_factory, "report", "spending", "--to", "2026-06-30")

    assert result.output.splitlines()[-1] == "Net spending 1214.56, 2026-06-01 to 2026-06-30"


def test_a_one_day_range_is_allowed(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _pin_today(monkeypatch, date(2026, 7, 15))

    result = _run(session_factory, "report", "spending", "--from", "2026-06-01", "--to", "2026-06-01")

    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[-2:] == ["Rent        600.00  100.0%", "Net spending 600.00, 2026-06-01 to 2026-06-01"]


def test_a_future_to_and_a_reversed_range_are_refused_with_budgets_text(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 2, 12))

    future = _run(session_factory, "report", "spending", "--to", "2026-02-13")
    reversed_ = _run(session_factory, "report", "spending", "--from", "2026-02-02", "--to", "2026-02-01")

    assert future.exit_code == 2 and reversed_.exit_code == 2
    assert "Invalid value for --to: 2026-02-13 is after today" in future.output
    assert "Invalid value for --from: 2026-02-02 is after the last date 2026-02-01" in reversed_.output


def test_an_empty_range_says_so(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _pin_today(monkeypatch, date(2026, 7, 15))

    result = _run(session_factory, "report", "spending", "--from", "2026-01-01", "--to", "2026-01-31")

    assert result.exit_code == 0
    assert result.output == "No spending in this range\n"


def test_spending_is_a_pure_read(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _pin_today(monkeypatch, date(2026, 7, 15))
    before = (_count(session_factory, Operation), _count(session_factory, OperationGroup))

    assert _run(session_factory, "report", "spending").exit_code == 0

    assert (_count(session_factory, Operation), _count(session_factory, OperationGroup)) == before
