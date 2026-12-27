"""Payday dates from the dated payday history (issue 185). Design §7, §13."""

from datetime import date

import pytest
from click.testing import CliRunner
from sqlalchemy import func, select

from kohle.app.cli.cli import cli
from kohle.domain.domain_errors import (
    InvalidRecurrence,
    NoStartPayday,
    NotASalaryAccount,
)
from kohle.domain.models import (
    START,
    CalendarEntry,
    Operation,
    OperationGroup,
    PaydayEntry,
)
from kohle.use_cases.operations import Redo, Undo
from kohle.use_cases.payday import (
    ListPaydays,
    PaydayChange,
    SetPayday,
    next_expected,
    payday_history,
    paydays,
)
from kohle.use_cases.recurrence import parse_recurrence
from kohle.use_cases.workday_calendar import calendar_lookup
from tests.calendar_helpers import CALENDARS


def _change(on: date, rule: str) -> PaydayChange:
    return PaydayChange(on, parse_recurrence(rule).unwrap())


def _calendar(*pairs: tuple[date, str]):
    return calendar_lookup([CalendarEntry(effective_from=on, code=code) for on, code in pairs], CALENDARS).unwrap()


def _on(*args) -> list[date]:
    return [p.on for p in paydays(*args)]


BY = _calendar((START, "DE-BY"))
SPEC_HISTORY = [_change(START, "last workday"), _change(date(2027, 2, 1), "last thu")]


# L1 -- the pure functions.


def test_the_spec_example_last_workday_then_last_thu() -> None:
    found = _on(SPEC_HISTORY, BY, date(2027, 1, 1), date(2027, 2, 28))

    assert found == [date(2027, 1, 29), date(2027, 2, 25)]  # 29 January is a Friday


def test_an_entry_owns_only_the_paydays_before_the_next_entry_starts() -> None:
    history = [_change(START, "day 25"), _change(date(2027, 3, 10), "day 5")]

    assert _on(history, BY, date(2027, 1, 1), date(2027, 5, 31)) == [
        date(2027, 1, 25), date(2027, 2, 25), date(2027, 4, 5), date(2027, 5, 5),
    ]  # fmt: skip


def test_a_shifted_date_counts_where_it_lands_so_the_new_entrys_first_payday_can_fall_outside_its_span() -> None:
    # 2027-05-01 is a Saturday: `workday 1` shifts it to 30 April, before the entry starts.
    history = [_change(START, "last workday"), _change(date(2027, 5, 1), "workday 1")]

    assert _on(history, BY, date(2027, 4, 1), date(2027, 6, 30)) == [date(2027, 4, 30), date(2027, 6, 1)]


def test_the_query_window_clamps_the_start_entry_so_nothing_walks_from_year_one() -> None:
    assert _on([_change(START, "day 1")], BY, date(2027, 3, 1), date(2027, 4, 30)) == [
        date(2027, 3, 1), date(2027, 4, 1),
    ]  # fmt: skip


def test_an_entry_wholly_outside_the_window_adds_nothing() -> None:
    assert _on(SPEC_HISTORY, BY, date(2027, 3, 1), date(2027, 3, 31)) == [date(2027, 3, 25)]
    assert _on(SPEC_HISTORY, BY, date(2026, 12, 1), date(2026, 12, 31)) == [date(2026, 12, 30)]


def test_next_expected_is_strictly_after_and_crosses_a_change() -> None:
    assert next_expected(SPEC_HISTORY, date(2027, 1, 28), BY).on == date(2027, 1, 29)
    assert next_expected(SPEC_HISTORY, date(2027, 1, 29), BY).on == date(2027, 2, 25)
    assert next_expected(SPEC_HISTORY, date(2027, 2, 25), BY).on == date(2027, 3, 25)


def test_next_expected_skips_to_the_next_entry_when_the_old_rule_lands_past_its_span() -> None:
    history = [_change(START, "day 25"), _change(date(2027, 3, 10), "day 5")]

    assert next_expected(history, date(2027, 2, 25), BY).on == date(2027, 4, 5)


def test_next_expected_from_the_start_entry_does_not_walk_from_year_one() -> None:
    assert next_expected([_change(START, "day 1")], date(2027, 3, 1), BY).on == date(2027, 4, 1)


def test_the_calendar_in_force_on_the_unshifted_date_decides_the_shift() -> None:
    # 2029-05-31 is Corpus Christi: a holiday in DE-BY, not in DE-BE.
    history = [_change(START, "last workday")]
    moved_before = _calendar((START, "DE-BY"), (date(2029, 5, 15), "DE-BE"))
    moved_after = _calendar((START, "DE-BY"), (date(2029, 6, 1), "DE-BE"))

    assert _on(history, moved_before, date(2029, 5, 1), date(2029, 5, 31)) == [date(2029, 5, 31)]
    assert _on(history, moved_after, date(2029, 5, 1), date(2029, 5, 31)) == [date(2029, 5, 30)]


def test_payday_history_parses_each_rule_once_oldest_first() -> None:
    entries = [
        PaydayEntry(effective_from=START, rule="last workday", employer=None),
        PaydayEntry(effective_from=date(2027, 2, 1), rule="last thu", employer="Acme GmbH"),
    ]

    assert payday_history(entries).unwrap() == SPEC_HISTORY


@pytest.mark.parametrize("entries", [[], [PaydayEntry(effective_from=date(2027, 2, 1), rule="last thu", employer=None)]])
def test_payday_history_refuses_a_history_without_a_start_entry(entries: list[PaydayEntry]) -> None:
    err = payday_history(entries).unwrap_err()

    assert isinstance(err, NoStartPayday)
    assert str(err) == (
        'no payday from the start of the ledger; record it with `kohle-cli payday set --from start "<rule>"`'
    )


def test_payday_history_refuses_a_stored_rule_it_cannot_parse() -> None:
    err = payday_history([PaydayEntry(effective_from=START, rule="fortnightly", employer=None)]).unwrap_err()

    assert isinstance(err, InvalidRecurrence)


# L2 -- the use cases on a ledger.


def _set(session_factory, on: date, rule: str, employer: str | None = None, account: str | None = None):
    return SetPayday(session_factory()).execute(on, rule, employer, account)


def _list(session_factory) -> list[tuple[date, str, str | None]]:
    return [(e.effective_from, e.rule, e.employer) for e in ListPaydays(session_factory()).execute().unwrap()]


def _labels(session_factory) -> list[str]:
    with session_factory() as s:
        return list(s.scalars(select(OperationGroup.label).order_by(OperationGroup.id)))


@pytest.mark.parametrize(
    "rule",
    [
        "day 25", "workday 25", "2nd fri", "last thu", "last workday", "last day",
        "every 2 weeks from 2026-01-02", "yearly 12-25",
    ],
)  # fmt: skip
def test_every_recurrence_kind_is_accepted_and_stored_canonically(session_factory, rule: str) -> None:
    assert _set(session_factory, START, rule).unwrap().rule == rule


def test_a_rule_is_stored_in_its_canonical_text(session_factory) -> None:
    entry = _set(session_factory, START, "  last   workday ").unwrap()

    assert entry.rule == "last workday"


def test_payday_is_not_a_payday_rule_and_nothing_is_written(session_factory) -> None:
    err = _set(session_factory, START, "payday").unwrap_err()

    assert isinstance(err, InvalidRecurrence)
    assert str(err).startswith("invalid rule 'payday'; expected one of: day N, ")
    assert _list(session_factory) == []
    assert _labels(session_factory) == []


def test_set_then_list_is_oldest_first_with_one_group_and_label_per_write(session_factory) -> None:
    _set(session_factory, date(2027, 2, 1), "last thu", "Acme GmbH").unwrap()
    _set(session_factory, START, "last workday").unwrap()

    assert _list(session_factory) == [
        (START, "last workday", None), (date(2027, 2, 1), "last thu", "Acme GmbH"),
    ]  # fmt: skip
    assert _labels(session_factory) == [
        "payday set 2027-02-01 last thu --employer Acme GmbH",
        "payday set start last workday",
    ]
    with session_factory() as s:
        creates = s.scalars(select(Operation).where(Operation.entity_type == "payday_entries")).all()
    assert [o.action for o in creates] == ["create", "create"]


def test_a_second_set_replaces_both_columns_so_an_omitted_employer_is_cleared(session_factory) -> None:
    _set(session_factory, START, "last workday", "Acme GmbH").unwrap()
    _set(session_factory, START, "last thu").unwrap()

    assert _list(session_factory) == [(START, "last thu", None)]
    with session_factory() as s:
        updates = s.scalars(select(Operation).where(Operation.action == "update").order_by(Operation.id)).all()
    assert [(o.field, o.state, o.after_state) for o in updates] == [
        ("rule", "last workday", "last thu"),
        ("employer", "Acme GmbH", None),
    ]
    assert _labels(session_factory)[-1] == "payday set start last thu"


def test_a_replace_that_changes_only_the_employer_updates_one_column(session_factory) -> None:
    _set(session_factory, START, "last workday", "Acme GmbH").unwrap()
    _set(session_factory, START, "last workday", "Beta AG").unwrap()

    with session_factory() as s:
        updates = s.scalars(select(Operation).where(Operation.action == "update")).all()
    assert [(o.field, o.state, o.after_state) for o in updates] == [("employer", "Acme GmbH", "Beta AG")]


def test_setting_the_identical_entry_again_writes_no_group(session_factory) -> None:
    _set(session_factory, START, "last workday", "Acme GmbH").unwrap()
    _set(session_factory, START, "last workday", "Acme GmbH").unwrap()

    with session_factory() as s:
        assert s.scalar(select(func.count(OperationGroup.id))) == 1


def test_a_dated_entry_is_accepted_without_a_start_entry(session_factory) -> None:
    _set(session_factory, date(2027, 2, 1), "last thu").unwrap()

    assert _list(session_factory) == [(date(2027, 2, 1), "last thu", None)]


def test_undo_and_redo_of_a_create(session_factory) -> None:
    _set(session_factory, START, "last workday").unwrap()

    Undo(session_factory()).execute().unwrap()
    assert _list(session_factory) == []

    Redo(session_factory()).execute().unwrap()
    assert _list(session_factory) == [(START, "last workday", None)]


def test_undo_and_redo_of_a_replace_restore_both_columns(session_factory) -> None:
    _set(session_factory, START, "last workday", "Acme GmbH").unwrap()
    _set(session_factory, START, "last thu").unwrap()

    Undo(session_factory()).execute().unwrap()
    assert _list(session_factory) == [(START, "last workday", "Acme GmbH")]

    Redo(session_factory()).execute().unwrap()
    assert _list(session_factory) == [(START, "last thu", None)]


def test_redo_of_a_create_is_refused_when_another_live_row_took_its_from_date(session_factory) -> None:
    _set(session_factory, START, "last workday").unwrap()
    Undo(session_factory()).execute().unwrap()
    _set(session_factory, START, "last thu").unwrap()

    err = Redo(session_factory()).execute().unwrap_err()

    assert str(err) == (
        "Cannot redo group 1 (payday set start last workday): a row from group 3 "
        "(payday set start last thu) holds the same unique key. Undo 3 first."
    )
    assert _list(session_factory) == [(START, "last thu", None)]


# L2 -- `--account` on SetPayday (issue 188, design §5.1).


@pytest.fixture
def accounts(session_factory):
    runner = CliRunner()
    for args in (
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Salary", "--type", "income"],
        ["account", "add", "Bonus", "--type", "income"],
        ["account", "add", "Base", "--parent", "Salary", "--type", "income"],
        ["account", "add", "Unclassified Income", "--type", "income"],
        ["account", "add", "Groceries"],
        ["account", "add", "Checking", "--type", "asset"],
    ):
        result = runner.invoke(cli, args, obj=session_factory)
        assert result.exit_code == 0, result.output
    return session_factory


def _entries(session_factory) -> list[tuple[date, str | None, str | None]]:
    return [
        (e.effective_from, e.employer, e.account.name if e.account else None)
        for e in ListPaydays(session_factory()).execute().unwrap()
    ]


def test_an_entry_stores_its_salary_account_and_the_label_names_it(accounts) -> None:
    _set(accounts, START, "last workday", "Acme", "Salary").unwrap()

    assert _entries(accounts) == [(START, "Acme", "Salary")]
    assert _labels(accounts)[-1] == "payday set start last workday --employer Acme --account Salary"


def test_a_parent_account_is_accepted(accounts) -> None:
    _set(accounts, START, "last workday", account="Salary").unwrap()
    _set(accounts, date(2027, 2, 1), "last thu", account="Base").unwrap()

    assert [e[2] for e in _entries(accounts)] == ["Salary", "Base"]
    assert _labels(accounts)[-1] == "payday set 2027-02-01 last thu --account Base"


@pytest.mark.parametrize(
    ("name", "problem"),
    [
        ("Nope", "no such account"),
        ("Unclassified Income", "it holds income no rule has classified yet; classify the salary to an income account of its own"),
        ("Groceries", "it is an expense account"),
        ("Checking", "it is an asset account"),
    ],
)
def test_a_non_income_or_missing_account_is_refused_with_the_accepted_list_and_nothing_written(
    accounts, name: str, problem: str
) -> None:
    before = len(_labels(accounts))

    err = _set(accounts, START, "last workday", account=name).unwrap_err()

    assert isinstance(err, NotASalaryAccount)
    assert str(err) == (
        f"{name!r} cannot be the salary account: {problem}; income accounts that can: Base, Bonus, Salary"
    )
    assert _entries(accounts) == []
    assert len(_labels(accounts)) == before


def test_with_no_income_account_the_refusal_says_how_to_add_one(session_factory) -> None:
    err = _set(session_factory, START, "last workday", account="Salary").unwrap_err()

    assert str(err).endswith("no income account can be yet, add one with `kohle-cli account add <name> --type income`")


def test_a_replace_without_account_clears_it_with_one_update_per_changed_column(accounts) -> None:
    _set(accounts, START, "last workday", account="Salary").unwrap()
    _set(accounts, START, "last workday").unwrap()

    assert _entries(accounts) == [(START, None, None)]
    with accounts() as s:
        updates = s.scalars(select(Operation).where(Operation.action == "update")).all()
    assert [(o.field, o.after_state) for o in updates] == [("account_id", None)]
    assert _labels(accounts)[-1] == "payday set start last workday"


def test_setting_the_identical_entry_with_its_account_writes_no_group(accounts) -> None:
    _set(accounts, START, "last workday", account="Salary").unwrap()
    before = len(_labels(accounts))

    _set(accounts, START, "last workday", account="Salary").unwrap()

    assert len(_labels(accounts)) == before


def test_undo_and_redo_of_an_account_change(accounts) -> None:
    _set(accounts, START, "last workday", account="Salary").unwrap()
    _set(accounts, START, "last workday", account="Bonus").unwrap()

    Undo(accounts()).execute().unwrap()
    assert _entries(accounts) == [(START, None, "Salary")]
    Redo(accounts()).execute().unwrap()
    assert _entries(accounts) == [(START, None, "Bonus")]


def _group_of(session_factory, label: str) -> int:
    with session_factory() as s:
        return s.scalar(select(OperationGroup.id).where(OperationGroup.label == label))


def test_undoing_the_account_add_is_refused_while_a_payday_entry_names_it(accounts) -> None:
    _set(accounts, START, "last workday", account="Bonus").unwrap()
    added = _group_of(accounts, "account add Bonus")
    paid = _group_of(accounts, "payday set start last workday --account Bonus")

    result = CliRunner().invoke(cli, ["undo", str(added)], obj=accounts)

    assert result.exit_code == 1
    assert result.output.startswith(f"Error: Cannot undo group {added} (account add Bonus): ")
    assert f"group {paid} (payday set start last workday --account Bonus)" in result.output


def test_redo_brings_back_the_account_before_the_payday_write_that_names_it(accounts) -> None:
    runner = CliRunner()
    runner.invoke(cli, ["account", "add", "Pay", "--type", "income"], obj=accounts)
    _set(accounts, START, "last workday", account="Pay").unwrap()
    assert runner.invoke(cli, ["undo"], obj=accounts).exit_code == 0
    added = _group_of(accounts, "account add Pay")
    assert runner.invoke(cli, ["undo", str(added)], obj=accounts).exit_code == 0

    assert runner.invoke(cli, ["redo"], obj=accounts).exit_code == 0
    assert runner.invoke(cli, ["redo"], obj=accounts).exit_code == 0

    assert _entries(accounts) == [(START, None, "Pay")]
