"""Spending report: the pure fold, and its agreement with `kohle-cli report budget`.

Design `dev/design/tui-graphs.md` §2, §9."""

from datetime import date
from decimal import Decimal

import pytest
from click.testing import CliRunner

from kohle.app.cli.cli import cli
from kohle.domain.models import (
    Account,
    AccountType,
    JournalEntry,
    JournalLine,
    Unit,
    UnitKind,
)
from kohle.use_cases.budgeting import BudgetAccounts, QueryBudget
from kohle.use_cases.spending import QuerySpending, spending_accounts, spending_rows
from tests.calendar_helpers import CALENDARS

START = date(2026, 6, 1)
END = date(2026, 6, 30)
IN_RANGE = date(2026, 6, 10)


def _account(id_: int, name: str, parent: int | None = None, type_: AccountType = AccountType.expense) -> Account:
    return Account(id=id_, name=name, type=type_, parent_id=parent)


def _partition(
    accounts: list[Account], people: frozenset[int] = frozenset(), unclassified: frozenset[int] = frozenset()
) -> BudgetAccounts:
    return BudgetAccounts({a.name: a for a in accounts}, people, unclassified)


def _line(account_id: int, amount: str, is_debit: bool = True, day: date = IN_RANGE) -> JournalLine:
    return JournalLine(
        id=hash((account_id, amount, is_debit, day)) % 10**9,
        account_id=account_id,
        quantity=Decimal(amount),
        unit_price=Decimal(1),
        is_debit=is_debit,
        entry=JournalEntry(entry_date=day),
        unit=Unit(identifier="EUR", name="EUR", kind=UnitKind.currency),
    )


def _shape(rows) -> list[tuple[str, int, Decimal]]:
    return [(r.name, r.depth, r.spent) for r in rows]


def test_a_category_is_the_sum_of_its_subtree_and_a_refund_lowers_it() -> None:
    partition = _partition([
        _account(1, "Food"), _account(2, "Groceries", 1), _account(3, "Restaurants", 1), _account(4, "Rent"),
    ])
    lines = [_line(2, "450"), _line(3, "150"), _line(2, "50", is_debit=False), _line(4, "600")]

    rows = spending_rows(partition, lines, START, END, {})

    assert _shape(rows) == [
        ("Rent", 0, Decimal(600)),
        ("Food", 0, Decimal(550)),
        ("Groceries", 1, Decimal(400)),
        ("Restaurants", 1, Decimal(150)),
    ]
    assert [(r.parent_id, r.has_children) for r in rows] == [(None, False), (None, True), (1, False), (1, False)]


def test_rows_are_depth_first_largest_first_with_ties_by_name() -> None:
    partition = _partition([_account(1, "B"), _account(2, "A"), _account(3, "C")])

    rows = spending_rows(partition, [_line(1, "10"), _line(2, "10"), _line(3, "20")], START, END, {})

    assert [r.name for r in rows] == ["C", "A", "B"]


def test_shares_are_of_the_positive_rows_at_each_level() -> None:
    partition = _partition([_account(1, "Food"), _account(2, "Rent"), _account(3, "Gifts"), _account(4, "Fees")])
    lines = [_line(1, "300"), _line(2, "100"), _line(3, "10", is_debit=False), _line(4, "5"), _line(4, "5", is_debit=False)]

    rows = {r.name: r for r in spending_rows(partition, lines, START, END, {})}

    assert rows["Food"].share == Decimal("0.75")
    assert rows["Rent"].share == Decimal("0.25")
    assert rows["Gifts"].share is None
    assert rows["Fees"].share == Decimal(0)


def test_share_is_none_when_nothing_at_the_level_is_positive() -> None:
    partition = _partition([_account(1, "Gifts"), _account(2, "Fees"), _account(3, "Other")])

    rows = spending_rows(partition, [_line(1, "10", is_debit=False), _line(2, "1"), _line(2, "1", is_debit=False)], START, END, {})

    assert [r.share for r in rows] == [None, None]


def test_accounts_without_lines_in_the_range_have_no_row_but_a_zero_net_one_does() -> None:
    partition = _partition([_account(1, "Food"), _account(2, "Rent"), _account(3, "Fees")])
    lines = [_line(1, "5"), _line(1, "5", is_debit=False), _line(2, "9", day=date(2026, 5, 31)), _line(2, "9", day=date(2026, 7, 1))]

    rows = spending_rows(partition, lines, START, END, {})

    assert _shape(rows) == [("Food", 0, Decimal(0))]


def test_a_one_day_range_and_its_edges_are_inclusive() -> None:
    partition = _partition([_account(1, "Food")])
    lines = [_line(1, "1", day=date(2026, 6, 9)), _line(1, "2", day=IN_RANGE), _line(1, "4", day=date(2026, 6, 11))]

    assert _shape(spending_rows(partition, lines, IN_RANGE, IN_RANGE, {})) == [("Food", 0, Decimal(2))]


def test_people_are_left_out_everywhere() -> None:
    partition = _partition(
        [_account(1, "People", type_=AccountType.asset), _account(2, "Anna", 1), _account(3, "Food"), _account(4, "Dinner", 3)],
        people=frozenset({1, 2}),
    )
    lines = [_line(2, "99"), _line(4, "10")]

    assert _shape(spending_rows(partition, lines, START, END, {})) == [("Food", 0, Decimal(10)), ("Dinner", 1, Decimal(10))]
    assert spending_accounts(partition) == {3, 4}


def test_a_person_under_a_category_is_not_counted_in_it() -> None:
    partition = _partition(
        [_account(1, "Food"), _account(2, "Anna", 1)], people=frozenset({2})
    )

    assert _shape(spending_rows(partition, [_line(1, "3"), _line(2, "99")], START, END, {})) == [("Food", 0, Decimal(3))]


def test_unclassified_expense_is_its_own_top_level_row_with_its_children() -> None:
    partition = _partition(
        [_account(1, "Unclassified Expense"), _account(2, "Odd", 1), _account(3, "Food")],
        unclassified=frozenset({1, 2}),
    )

    rows = spending_rows(partition, [_line(1, "4"), _line(2, "6"), _line(3, "20")], START, END, {})

    assert _shape(rows) == [("Food", 0, Decimal(20)), ("Unclassified Expense", 0, Decimal(10)), ("Odd", 1, Decimal(6))]


def test_unclassified_filed_under_a_category_is_top_level_and_not_in_the_category() -> None:
    partition = _partition(
        [_account(1, "Food"), _account(2, "Unclassified Expense", 1), _account(3, "Groceries", 1)],
        unclassified=frozenset({2}),
    )

    rows = spending_rows(partition, [_line(2, "7"), _line(3, "5")], START, END, {})

    assert _shape(rows) == [("Unclassified Expense", 0, Decimal(7)), ("Food", 0, Decimal(5)), ("Groceries", 1, Decimal(5))]
    assert [r.parent_id for r in rows] == [None, None, 1]


def test_an_expense_under_an_asset_under_an_expense_is_counted_once() -> None:
    partition = _partition([
        _account(1, "Food"), _account(2, "Pantry", 1, AccountType.asset), _account(3, "Jar", 2),
    ])

    rows = spending_rows(partition, [_line(3, "8")], START, END, {})

    assert _shape(rows) == [("Food", 0, Decimal(8)), ("Pantry", 1, Decimal(8)), ("Jar", 2, Decimal(8))]


def test_an_asset_under_an_expense_category_is_counted_and_listed() -> None:
    partition = _partition([_account(1, "Food"), _account(2, "Pantry", 1, AccountType.asset)])

    assert _shape(spending_rows(partition, [_line(2, "8")], START, END, {})) == [
        ("Food", 0, Decimal(8)), ("Pantry", 1, Decimal(8)),
    ]


def test_accounts_that_are_not_expense_and_have_no_expense_ancestor_have_no_row() -> None:
    partition = _partition([_account(1, "Cash", type_=AccountType.asset), _account(2, "Salary", type_=AccountType.income)])

    assert spending_rows(partition, [_line(1, "5"), _line(2, "5")], START, END, {}) == []
    assert spending_accounts(partition) == frozenset()


def test_lot_cost_replaces_the_recorded_value() -> None:
    partition = _partition([_account(1, "Food")])
    line = _line(1, "45000")

    rows = spending_rows(partition, [line], START, END, {line.id: Decimal(500)})

    assert rows[0].spent == Decimal(500)


@pytest.fixture
def ledger(session_factory):
    def run(*args: str) -> None:
        result = CliRunner().invoke(cli, list(args), obj=session_factory)
        assert result.exit_code == 0, result.output

    for args in (
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Unclassified Expense"],
        ["account", "add", "Food"],
        ["account", "add", "Groceries", "--parent", "Food"],
        ["account", "add", "Bakery", "--parent", "Food"],
        ["account", "add", "Fun"],
        ["account", "add", "Cash", "--type", "asset"],
        ["account", "add", "IndianBank", "--type", "asset"],
        ["account", "add", "Anna", "--parent", "People"],
        ["unit", "add", "INR", "Indian rupee", "--kind", "currency"],
        ["workday-calendar", "set", "--from", "start", "DE-BY"],
        ["record", "2026-01-01", "Remit", "90000", "--from", "Cash", "--to", "IndianBank", "--to-unit", "INR", "--total", "1000"],
    ):
        run(*args)
    return run


def _spend(run, day: str, amount: str, account: str, refund: bool = False) -> None:
    sides = ("--from", account, "--to", "Cash") if refund else ("--from", "Cash", "--to", account)
    run("record", day, "x", amount, *sides)


@pytest.mark.parametrize(
    ("cap_account", "rule", "periods"),
    [
        ("Groceries", "day 1", [(date(2026, 2, 1), date(2026, 2, 28)), (date(2026, 3, 1), date(2026, 3, 31))]),
        ("Fun", "every 2 weeks from 2026-02-02", [(date(2026, 2, 2), date(2026, 2, 15)), (date(2026, 2, 16), date(2026, 3, 1))]),
        ("Food", "day 1", [(date(2026, 2, 1), date(2026, 2, 28)), (date(2026, 3, 1), date(2026, 3, 31))]),
        ("Groceries", "day 1", [(date(2026, 4, 1), date(2026, 4, 30))]),
    ],
    ids=["monthly", "non-monthly", "parent with children", "currency expense"],
)
def test_a_period_equals_the_budget_spent_for_that_period(session_factory, ledger, cap_account, rule, periods) -> None:
    ledger("spending-cap", "set", cap_account, "300", rule, "--from", "2026-01-01")
    for day, amount, account in (
        ("2026-02-03", "40", "Groceries"), ("2026-02-10", "25", "Bakery"), ("2026-02-12", "9", "Fun"),
        ("2026-02-20", "13", "Fun"), ("2026-03-05", "70", "Groceries"), ("2026-03-07", "5", "Anna"),
        ("2026-03-08", "7", "Unclassified Expense"), ("2026-03-09", "11", "Bakery"),
    ):
        _spend(ledger, day, amount, account)
    _spend(ledger, "2026-02-11", "10", "Bakery", refund=True)
    ledger("record", "2026-04-05", "currency", "45000", "--from", "IndianBank", "--to", "Groceries", "--currency", "INR", "--rate", "0.02")

    budget = QueryBudget(session_factory()).execute(date(2026, 1, 1), date(2026, 4, 30), date(2026, 4, 30), calendars=CALENDARS).unwrap()
    for start, end in periods:
        spent = next(r.spent for r in budget.rows if r.account == cap_account and r.period.start == start)
        rows = QuerySpending(session_factory()).execute(start, end).unwrap()
        figure = next((r.spent for r in rows if r.name == cap_account), Decimal(0))
        assert figure == spent
