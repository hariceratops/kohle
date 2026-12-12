from datetime import date
from decimal import Decimal

from kohle.domain.models import AccountType
from kohle.use_cases.accounts import AddAccount, ListAccount
from kohle.use_cases.reporting import QueryRangeBalances
from tests.tui_helpers import cli

START, END = date(2026, 3, 1), date(2026, 3, 30)


def _ledger(session_factory) -> dict[str, int]:
    AddAccount(session_factory()).execute("Assets", AccountType.asset).unwrap()
    AddAccount(session_factory()).execute("Checking", AccountType.asset, None, "Assets").unwrap()
    AddAccount(session_factory()).execute("Loan", AccountType.liability).unwrap()
    AddAccount(session_factory()).execute("Groceries", AccountType.expense).unwrap()
    AddAccount(session_factory()).execute("Salary", AccountType.income).unwrap()
    for day, description, amount, source, target in (
        ("2026-01-05", "pay", "1000", "Salary", "Checking"),
        ("2026-02-10", "rent", "700", "Checking", "Groceries"),
        ("2026-03-05", "market", "12.50", "Checking", "Groceries"),
        ("2026-03-10", "bakery", "4", "Checking", "Groceries"),
        ("2026-03-12", "loan", "50", "Loan", "Checking"),
    ):
        result = cli(["record", day, description, amount, "--from", source, "--to", target], session_factory)
        assert result.exit_code == 0, result.output
    return {row.name: row.id for row in ListAccount(session_factory()).execute().unwrap()}


def _pair(session_factory, ids: dict[str, int], name: str) -> tuple[Decimal, Decimal]:
    balances = QueryRangeBalances(session_factory()).execute(ids[name], START, END).unwrap()
    return balances.opening, balances.closing


def test_an_asset_opens_and_closes_with_the_lines_between(session_factory) -> None:
    ids = _ledger(session_factory)

    assert _pair(session_factory, ids, "Checking") == (Decimal(300), Decimal("333.5"))


def test_a_parent_is_the_sum_of_its_subtree(session_factory) -> None:
    ids = _ledger(session_factory)

    assert _pair(session_factory, ids, "Assets") == _pair(session_factory, ids, "Checking")


def test_credits_are_negative_on_every_type(session_factory) -> None:
    ids = _ledger(session_factory)

    assert _pair(session_factory, ids, "Loan") == (Decimal(0), Decimal(-50))
    assert _pair(session_factory, ids, "Salary") == (Decimal(-1000), Decimal(-1000))


def test_an_expense_shows_the_same_pair(session_factory) -> None:
    ids = _ledger(session_factory)

    assert _pair(session_factory, ids, "Groceries") == (Decimal(700), Decimal("716.5"))


def test_a_range_before_any_line_opens_at_zero(session_factory) -> None:
    ids = _ledger(session_factory)

    balances = QueryRangeBalances(session_factory()).execute(ids["Checking"], date(2025, 1, 1), date(2025, 12, 31)).unwrap()

    assert (balances.opening, balances.closing) == (Decimal(0), Decimal(0))


def test_the_first_possible_day_does_not_overflow(session_factory) -> None:
    ids = _ledger(session_factory)

    balances = QueryRangeBalances(session_factory()).execute(ids["Checking"], date.min, END).unwrap()

    assert balances.closing == Decimal("333.5")
