"""Layer 2 — CLI tests over a real SQLite ledger.

Design §16.4: spending-cap set, spending-cap end, spending-cap list, budget.
"""

from datetime import date

import pytest
from click.testing import CliRunner
from sqlalchemy import func, select

from kohle.app.cli.cli import cli
from kohle.domain.models import Operation, OperationGroup


def _run(session_factory, *args: str):
    return CliRunner().invoke(cli, list(args), obj=session_factory)


def _ledger(session_factory) -> None:
    for args in (
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Unclassified Expense"],
        ["account", "add", "Food"],
        ["account", "add", "Groceries"],
        ["account", "add", "Salary", "--type", "income"],
        ["account", "add", "Cash", "--type", "asset"],
        ["account", "add", "Card", "--type", "liability"],
        ["account", "add", "Anna", "--parent", "People"],
    ):
        result = _run(session_factory, *args)
        assert result.exit_code == 0, result.output


def _operations(session_factory) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(Operation))


def test_set_cap_records_entries_and_list_caps_shows_every_history_oldest_first(session_factory) -> None:
    _ledger(session_factory)

    first = _run(session_factory, "spending-cap", "set", "Groceries", "400", "day 1", "--from", "2026-03-10")
    second = _run(session_factory, "spending-cap", "set", "Groceries", "300", "day  1", "--from", "2026-01-01")
    parent = _run(session_factory, "spending-cap", "set", "Food", "0", "yearly 3-1", "--from", "2027-03-01")
    listed = _run(session_factory, "spending-cap", "list")

    assert first.output == "Set cap on Groceries from 2026-03-10: 400.00, day 1\n"
    assert second.exit_code == 0 and parent.exit_code == 0, second.output + parent.output
    rows = [line.split(None, 3) for line in listed.output.splitlines()[2:]]
    assert rows == [
        ["Food", "2027-03-01", "0.00", "yearly 03-01"],
        ["Groceries", "2026-01-01", "300.00", "day 1"],
        ["Groceries", "2026-03-10", "400.00", "day 1"],
    ]


def test_set_cap_on_an_existing_date_replaces_the_entry(session_factory) -> None:
    _ledger(session_factory)
    _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")
    before = _operations(session_factory)

    _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")
    assert _operations(session_factory) == before, "an identical replay writes nothing"

    _run(session_factory, "spending-cap", "set", "Groceries", "350", "day 5", "--from", "2026-01-01")
    listed = _run(session_factory, "spending-cap", "list").output.splitlines()[2:]
    assert [line.split(None, 3)[2:] for line in listed] == [["350.00", "day 5"]]
    # One operation per changed column: amount and rule.
    assert _operations(session_factory) == before + 2


def test_each_successful_set_cap_is_one_audit_operation(session_factory) -> None:
    _ledger(session_factory)
    before = _operations(session_factory)

    _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")

    assert _operations(session_factory) == before + 1
    with session_factory() as session:
        last = session.scalars(select(Operation).order_by(Operation.id.desc())).first()
        assert (last.entity_type, last.action) == ("cap_entries", "create")


def test_list_caps_with_no_caps_says_how_to_set_one(session_factory) -> None:
    result = _run(session_factory, "spending-cap", "list")

    assert result.exit_code == 0
    assert result.output.startswith("No caps; set one with `kohle-cli spending-cap set")


@pytest.mark.parametrize(
    ("args", "fragments"),
    [
        (["Unclassified Expense", "300", "day 1"], ["it has its own row in budget", "Groceries"]),
        (["Salary", "300", "day 1"], ["it is an income account", "Groceries"]),
        (["Cash", "300", "day 1"], ["it is an asset account"]),
        (["Card", "300", "day 1"], ["it is an liability account"]),
        (["Anna", "300", "day 1"], ["it is a person under People"]),
        (["Nowhere", "300", "day 1"], ["no such account", "Food, Groceries"]),
        (["Groceries", "300", "every 1 year from 2026-01-01"], ["unit"]),
        (["Groceries", "300", "fortnightly"], ["one of:", "last workday"]),
        (["Groceries", "NaN", "day 1"], ["invalid cap amount NaN", "0 or more"]),
    ],
    ids=["unclassified", "income", "asset", "liability", "person", "missing", "bad unit", "bad rule", "nan"],
)
def test_a_refused_set_cap_writes_nothing_and_names_the_bad_part(session_factory, args, fragments) -> None:
    _ledger(session_factory)
    _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")
    listed, operations = _run(session_factory, "spending-cap", "list").output, _operations(session_factory)

    result = _run(session_factory, "spending-cap", "set", *args, "--from", "2026-02-01")

    assert result.exit_code == 1, result.output
    for fragment in fragments:
        assert fragment in result.output
    assert _run(session_factory, "spending-cap", "list").output == listed
    assert _operations(session_factory) == operations


def test_a_negative_amount_is_refused_and_writes_nothing(session_factory) -> None:
    _ledger(session_factory)
    operations = _operations(session_factory)

    result = _run(session_factory, "spending-cap", "set", "--from", "2026-01-01", "Groceries", "--", "-5", "day 1")

    assert result.exit_code == 1
    assert "invalid cap amount -5; expected a number of 0 or more" in result.output
    assert _operations(session_factory) == operations


def test_a_bad_date_is_a_usage_error_that_writes_nothing(session_factory) -> None:
    _ledger(session_factory)
    operations = _operations(session_factory)

    bad = _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-13-01")
    missing = _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1")

    assert bad.exit_code == 2 and missing.exit_code == 2
    assert _operations(session_factory) == operations


def test_caps_are_never_written_to_config_toml(session_factory, tmp_path) -> None:
    _ledger(session_factory)

    _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")

    assert not (tmp_path / "xdg-config" / "kohle" / "config.toml").exists()


def _pin_today(monkeypatch: pytest.MonkeyPatch, pinned: date) -> None:
    class PinnedDate(date):
        @classmethod
        def today(cls) -> "PinnedDate":
            return cls(pinned.year, pinned.month, pinned.day)

    monkeypatch.setattr("kohle.app.cli.cli.date", PinnedDate)


def _spend(session_factory, day: str, amount: str, account: str = "Groceries", refund: bool = False) -> None:
    sides = ("--from", account, "--to", "Cash") if refund else ("--from", "Cash", "--to", account)
    result = _run(session_factory, "record", day, "x", amount, *sides)
    assert result.exit_code == 0, result.output


def _summary(output: str) -> list[tuple[str, str, str, str]]:
    parsed = []
    for line in output.splitlines()[-2:]:
        *account, start, end, _cap, spent, _over, _note = line.split()
        parsed.append((" ".join(account), start, end, spent))
    return parsed


def _count(session_factory, model) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(model))


def test_budget_compares_spending_with_the_cap_per_period(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "workday-calendar", "set", "--from", "start", "DE-BY")
    _run(session_factory, "account", "add", "Bakery", "--parent", "Food")
    _run(session_factory, "account", "add", "Dairy", "--parent", "Food")
    _run(session_factory, "spending-cap", "set", "Food", "300", "day 1", "--from", "2026-01-01")
    _spend(session_factory, "2026-01-05", "100", "Bakery")
    _spend(session_factory, "2026-01-09", "30", "Bakery", refund=True)
    _spend(session_factory, "2026-02-10", "250", "Bakery")
    _spend(session_factory, "2026-02-11", "100", "Dairy")
    _spend(session_factory, "2026-02-11", "999", "Groceries")
    _pin_today(monkeypatch, date(2026, 2, 12))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 0, result.output
    rows = [line.split(None, 6) for line in result.output.splitlines()[2:-2]]
    assert rows == [
        ["Food", "2026-01-01", "2026-01-31", "300.00", "70.00", "-230.00", "-"],
        ["Food", "2026-02-01", "2026-02-28", "300.00", "350.00", "50.00", "over, partial day 12 of 28"],
    ]
    assert _summary(result.output) == [
        ("Unclassified Expense", "2026-01-01", "2026-02-12", "0.00"),
        ("(uncapped)", "2026-01-01", "2026-02-12", "999.00"),
    ]


def test_budget_range_defaults_and_future_periods(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "workday-calendar", "set", "--from", "start", "DE-BY")
    _run(session_factory, "spending-cap", "set", "Food", "300", "day 1", "--from", "2025-11-01")
    _pin_today(monkeypatch, date(2026, 2, 12))

    default = _run(session_factory, "report", "budget").output.splitlines()[2:-2]
    explicit = _run(session_factory, "report", "budget", "--from", "2025-12-15", "--to", "2026-01-05").output.splitlines()[2:-2]

    assert [line.split()[1] for line in default] == ["2026-01-01", "2026-02-01"]
    assert [line.split()[1] for line in explicit] == ["2025-12-01", "2026-01-01"]


def test_a_future_cap_is_listed_but_not_in_budget_until_it_starts(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "workday-calendar", "set", "--from", "start", "DE-BY")
    _run(session_factory, "spending-cap", "set", "Food", "300", "day 1", "--from", "2026-01-01")
    _run(session_factory, "spending-cap", "set", "Food", "500", "day 1", "--from", "2026-06-01")
    _pin_today(monkeypatch, date(2026, 2, 12))

    budget = _run(session_factory, "report", "budget", "--from", "2026-01-01").output.splitlines()[2:-2]
    listed = _run(session_factory, "spending-cap", "list").output

    assert [line.split()[1:4] for line in budget] == [
        ["2026-01-01", "2026-01-31", "300.00"],
        ["2026-02-01", "2026-02-28", "300.00"],
    ]
    assert "2026-06-01" in listed


def test_budget_rejects_a_future_to_and_a_reversed_range(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 2, 12))

    assert _run(session_factory, "report", "budget", "--to", "2026-02-13").exit_code == 2
    assert _run(session_factory, "report", "budget", "--from", "2026-02-02", "--to", "2026-02-01").exit_code == 2


def test_budget_is_a_pure_read_and_calls_no_price_plugin(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "workday-calendar", "set", "--from", "start", "DE-BY")
    _run(session_factory, "spending-cap", "set", "Food", "300", "day 1", "--from", "2026-01-01")
    _spend(session_factory, "2026-01-05", "100", "Groceries")
    _pin_today(monkeypatch, date(2026, 2, 12))

    def boom(*_args, **_kwargs):
        raise AssertionError("no price plugin may load")

    monkeypatch.setattr("kohle.app.cli.cli.load_price_plugins", boom)
    before = (_count(session_factory, Operation), _count(session_factory, OperationGroup))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 0, result.output
    assert (_count(session_factory, Operation), _count(session_factory, OperationGroup)) == before


@pytest.mark.parametrize("rule", ["workday 25", "1st fri", "last fri", "last workday"])
def test_budget_refuses_a_shifting_kind_without_a_bundesland(session_factory, monkeypatch, rule) -> None:
    _ledger(session_factory)
    _run(session_factory, "spending-cap", "set", "Food", "300", rule, "--from", "2026-01-01")
    _pin_today(monkeypatch, date(2026, 2, 12))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 1
    assert "workday-calendar set --from start" in result.output


def test_budget_periods_follow_a_last_weekday_cap(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "workday-calendar", "set", "--from", "start", "DE-BY")
    _run(session_factory, "spending-cap", "set", "Food", "300", "last fri", "--from", "2026-01-01")
    _pin_today(monkeypatch, date(2026, 3, 31))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 0, result.output
    rows = [line.split()[:3] for line in result.output.splitlines()[2:-2]]
    assert rows == [
        ["Food", "2026-01-01", "2026-01-29"],
        ["Food", "2026-01-30", "2026-02-26"],
        ["Food", "2026-02-27", "2026-03-26"],
        ["Food", "2026-03-27", "2026-04-23"],
    ]


@pytest.mark.parametrize(
    "rule", ["day 1", "last day", "every 2 weeks from 2026-01-02", "yearly 01-15"]
)
def test_budget_needs_no_bundesland_for_non_shifting_kinds(session_factory, monkeypatch, rule) -> None:
    _ledger(session_factory)
    _run(session_factory, "spending-cap", "set", "Food", "300", rule, "--from", "2026-01-01")
    _pin_today(monkeypatch, date(2026, 2, 12))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[2].split()[0] == "Food"


def test_end_cap_is_one_operation_listed_and_a_replay_writes_nothing(session_factory) -> None:
    _ledger(session_factory)
    _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")
    before = _operations(session_factory)

    result = _run(session_factory, "spending-cap", "end", "Groceries", "--from", "2026-04-01")
    replay = _run(session_factory, "spending-cap", "end", "Groceries", "--from", "2026-04-01")

    assert result.output == "Ended cap on Groceries from 2026-04-01\n"
    assert replay.exit_code == 0, replay.output
    assert _operations(session_factory) == before + 1
    with session_factory() as session:
        last = session.scalars(select(Operation).order_by(Operation.id.desc())).first()
        assert (last.entity_type, last.action) == ("cap_entries", "create")
    listed = _run(session_factory, "spending-cap", "list").output.splitlines()[2:]
    assert [line.split(None, 3) for line in listed] == [
        ["Groceries", "2026-01-01", "300.00", "day 1"],
        ["Groceries", "2026-04-01", "-", "no cap"],
    ]


def test_end_cap_on_a_date_holding_a_cap_replaces_it(session_factory) -> None:
    _ledger(session_factory)
    _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")
    _run(session_factory, "spending-cap", "set", "Groceries", "400", "day 1", "--from", "2026-03-10")

    result = _run(session_factory, "spending-cap", "end", "Groceries", "--from", "2026-03-10")

    assert result.exit_code == 0, result.output
    listed = _run(session_factory, "spending-cap", "list").output.splitlines()[2:]
    assert [line.split(None, 3)[1:] for line in listed] == [
        ["2026-01-01", "300.00", "day 1"],
        ["2026-03-10", "-", "no cap"],
    ]


@pytest.mark.parametrize(
    ("setup", "args", "fragments"),
    [
        (False, ["Groceries", "--from", "2026-05-01"], ["Groceries has no cap in force on 2026-05-01", "spending-cap", "list"]),
        (True, ["Groceries", "--from", "2025-12-31"], ["no cap in force on 2025-12-31"]),
        (True, ["Nowhere", "--from", "2026-05-01"], ["no such account", "Food, Groceries"]),
        (True, ["Salary", "--from", "2026-05-01"], ["it is an income account"]),
    ],
    ids=["never capped", "before the first cap", "unknown account", "income account"],
)
def test_a_refused_end_cap_writes_nothing_and_names_the_bad_part(session_factory, setup, args, fragments) -> None:
    _ledger(session_factory)
    if setup:
        _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")
        _run(session_factory, "spending-cap", "end", "Groceries", "--from", "2026-03-01")
    listed, operations = _run(session_factory, "spending-cap", "list").output, _operations(session_factory)

    result = _run(session_factory, "spending-cap", "end", *args)

    assert result.exit_code == 1, result.output
    for fragment in fragments:
        assert fragment in result.output
    assert _run(session_factory, "spending-cap", "list").output == listed
    assert _operations(session_factory) == operations


def test_end_cap_after_an_earlier_end_is_refused(session_factory) -> None:
    _ledger(session_factory)
    _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")
    _run(session_factory, "spending-cap", "end", "Groceries", "--from", "2026-03-01")
    operations = _operations(session_factory)

    result = _run(session_factory, "spending-cap", "end", "Groceries", "--from", "2026-06-01")

    assert result.exit_code == 1
    assert "no cap in force on 2026-06-01" in result.output
    assert _operations(session_factory) == operations


def test_end_cap_needs_a_valid_from(session_factory) -> None:
    _ledger(session_factory)

    missing = _run(session_factory, "spending-cap", "end", "Groceries")
    bad = _run(session_factory, "spending-cap", "end", "Groceries", "--from", "2026-13-01")

    assert missing.exit_code == 2 and bad.exit_code == 2


def test_budget_shows_no_periods_from_the_end_date_and_cuts_the_running_one(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "spending-cap", "set", "Groceries", "300", "day 1", "--from", "2026-01-01")
    _run(session_factory, "spending-cap", "end", "Groceries", "--from", "2026-03-10")
    _spend(session_factory, "2026-03-20", "50")
    _pin_today(monkeypatch, date(2026, 5, 12))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 0, result.output
    rows = [line.split(None, 6) for line in result.output.splitlines()[2:-2]]
    assert [r[:4] + [r[6]] for r in rows] == [
        ["Groceries", "2026-01-01", "2026-01-31", "300.00", "-"],
        ["Groceries", "2026-02-01", "2026-02-28", "300.00", "-"],
        ["Groceries", "2026-03-01", "2026-03-09", "300.00", "short"],
    ]
    assert _summary(result.output)[1] == ("(uncapped)", "2026-01-01", "2026-05-12", "50.00")


def test_budget_always_shows_both_summary_rows_even_with_no_caps_and_no_spending(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _pin_today(monkeypatch, date(2026, 2, 12))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 0, result.output
    assert _summary(result.output) == [
        ("Unclassified Expense", "2026-01-01", "2026-02-12", "0.00"),
        ("(uncapped)", "2026-01-01", "2026-02-12", "0.00"),
    ]


def test_an_unclassified_line_is_only_in_the_unclassified_row(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "spending-cap", "set", "Food", "300", "day 1", "--from", "2026-01-01")
    _spend(session_factory, "2026-01-05", "40", "Unclassified Expense")
    _spend(session_factory, "2026-01-06", "15", "Groceries")
    _pin_today(monkeypatch, date(2026, 2, 12))

    result = _run(session_factory, "report", "budget")

    assert [(a, spent) for a, _, _, spent in _summary(result.output)] == [
        ("Unclassified Expense", "40.00"),
        ("(uncapped)", "15.00"),
    ]


def test_summary_rows_cover_only_the_requested_range(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _spend(session_factory, "2026-01-05", "40", "Unclassified Expense")
    _spend(session_factory, "2026-02-05", "7", "Unclassified Expense")
    _spend(session_factory, "2026-01-06", "15", "Groceries")
    _spend(session_factory, "2026-02-06", "3", "Groceries")
    _pin_today(monkeypatch, date(2026, 2, 12))

    result = _run(session_factory, "report", "budget", "--from", "2026-02-01", "--to", "2026-02-10")

    assert _summary(result.output) == [
        ("Unclassified Expense", "2026-02-01", "2026-02-10", "7.00"),
        ("(uncapped)", "2026-02-01", "2026-02-10", "3.00"),
    ]


def test_net_worth_history_is_unchanged_by_caps_and_budget(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "workday-calendar", "set", "--from", "start", "DE-BY")
    _spend(session_factory, "2026-01-05", "40")
    _pin_today(monkeypatch, date(2026, 2, 12))
    args = ("report", "net-worth-history", "--from", "2026-01-01", "--to", "2026-02-12")
    before = _run(session_factory, *args)
    assert before.exit_code == 0, before.output

    _run(session_factory, "spending-cap", "set", "Food", "300", "day 1", "--from", "2026-01-01")
    _run(session_factory, "spending-cap", "end", "Food", "--from", "2026-02-01")
    _run(session_factory, "report", "budget")

    assert _run(session_factory, *args).output == before.output


def _budget_rows(output: str) -> list[list[str]]:
    return [line.split()[:3] for line in output.splitlines()[2:-2]]


def test_budget_refuses_a_payday_cap_without_a_start_payday(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "workday-calendar", "set", "--from", "start", "DE-BY")
    _run(session_factory, "payday", "set", "--from", "2026-02-01", "day 25")
    _run(session_factory, "spending-cap", "set", "Food", "300", "payday", "--from", "2026-01-01")
    _pin_today(monkeypatch, date(2026, 3, 12))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 1
    assert 'kohle-cli payday set --from start "<rule>"' in result.output


def test_a_payday_cap_budget_needs_no_calendar_when_payday_does_not_shift(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "payday", "set", "--from", "start", "day 25")
    _run(session_factory, "spending-cap", "set", "Food", "300", "payday", "--from", "2026-01-25")
    _pin_today(monkeypatch, date(2026, 3, 12))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 0, result.output
    assert _budget_rows(result.output) == [
        ["Food", "2026-01-25", "2026-02-24"],
        ["Food", "2026-02-25", "2026-03-24"],
    ]


def test_a_shifting_payday_with_a_payday_cap_needs_the_calendar(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "payday", "set", "--from", "start", "last workday")
    _run(session_factory, "spending-cap", "set", "Food", "300", "payday", "--from", "2026-01-01")
    _pin_today(monkeypatch, date(2026, 3, 12))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 1
    assert "workday-calendar set --from start" in result.output


def test_a_payday_cap_is_set_without_a_payday_history_and_listed(session_factory) -> None:
    _ledger(session_factory)

    result = _run(session_factory, "spending-cap", "set", "Food", "300", "payday", "--from", "2026-01-01")
    listed = _run(session_factory, "spending-cap", "list")

    assert result.exit_code == 0, result.output
    assert result.output == "Set cap on Food from 2026-01-01: 300.00, payday\n"
    assert listed.output.splitlines()[2].split() == ["Food", "2026-01-01", "300.00", "payday"]


def test_a_payday_cap_on_a_fresh_init_ledger_refuses_naming_payday_set(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "workday-calendar", "set", "--from", "start", "DE-BY")
    _run(session_factory, "spending-cap", "set", "Food", "300", "payday", "--from", "2026-01-01")
    _pin_today(monkeypatch, date(2026, 2, 12))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 1
    assert "kohle-cli payday set --from start" in result.output


def test_one_payday_set_redates_payday_caps_and_leaves_a_day_one_cap(session_factory, monkeypatch) -> None:
    _ledger(session_factory)
    _run(session_factory, "payday", "set", "--from", "start", "day 25")
    _run(session_factory, "spending-cap", "set", "Food", "300", "payday", "--from", "2026-01-25")
    _run(session_factory, "spending-cap", "set", "Groceries", "100", "day 1", "--from", "2026-01-01")
    _pin_today(monkeypatch, date(2026, 4, 30))
    before = _budget_rows(_run(session_factory, "report", "budget").output)

    _run(session_factory, "payday", "set", "--from", "2026-03-01", "day 20")
    after = _budget_rows(_run(session_factory, "report", "budget").output)

    groceries = [r for r in before if r[0] == "Groceries"]
    assert groceries and groceries == [r for r in after if r[0] == "Groceries"]
    assert [r for r in before if r[0] == "Food"] != [r for r in after if r[0] == "Food"]
    assert [r[1:] for r in after if r[0] == "Food"][:3] == [
        ["2026-01-25", "2026-02-24"],
        ["2026-02-25", "2026-03-19"],
        ["2026-03-20", "2026-04-19"],
    ]


def test_a_bad_cap_rule_lists_payday_and_a_bad_sampling_rule_does_not(session_factory) -> None:
    _ledger(session_factory)

    cap = _run(session_factory, "spending-cap", "set", "Food", "300", "fortnightly", "--from", "2026-01-01")
    sampling = _run(session_factory, "net-worth-sampling", "set", "mid-month: fortnightly")

    assert cap.exit_code == 1 and "payday" in cap.output
    assert sampling.exit_code != 0 and "payday" not in sampling.output


def _salary_ledger(session_factory, *credits: str) -> None:
    _ledger(session_factory)
    for args in (
        ["payday", "set", "--from", "start", "day 15", "--account", "Salary"],
        ["spending-cap", "set", "Food", "300", "payday", "--from", "2026-05-01"],
        ["spending-cap", "set", "Groceries", "100", "day 1", "--from", "2026-05-01"],
        *(["record", day, "salary", "2600", "--from", "Salary", "--to", "Cash"] for day in credits),
    ):
        result = _run(session_factory, *args)
        assert result.exit_code == 0, result.output


def _notes(output: str, account: str) -> list[str]:
    return [line.split(None, 6)[-1] for line in output.splitlines()[2:] if line.startswith(account + " ")]


def test_an_overdue_payday_cap_row_carries_the_marker_beside_the_partial_day(session_factory, monkeypatch) -> None:
    _salary_ledger(session_factory, "2026-05-28")
    _pin_today(monkeypatch, date(2026, 6, 17))

    result = _run(session_factory, "report", "budget")

    assert result.exit_code == 0, result.output
    assert _notes(result.output, "Food") == ["short", "partial day 21 of 21, salary overdue since 2026-06-15"]
    assert _notes(result.output, "Groceries")[-1] == "partial day 17 of 30"


def test_the_marker_shows_on_the_forecast_day_and_not_the_day_before(session_factory, monkeypatch) -> None:
    _salary_ledger(session_factory, "2026-05-28")

    _pin_today(monkeypatch, date(2026, 6, 14))
    before = _run(session_factory, "report", "budget").output
    _pin_today(monkeypatch, date(2026, 6, 15))
    on_the_day = _run(session_factory, "report", "budget").output

    assert _notes(before, "Food")[-1] == "partial day 18 of 18"
    assert _notes(on_the_day, "Food")[-1] == "partial day 19 of 19, salary overdue since 2026-06-15"


def test_a_new_credit_closes_the_overdue_period_and_the_marker_goes(session_factory, monkeypatch) -> None:
    _salary_ledger(session_factory, "2026-05-28", "2026-06-16")
    _pin_today(monkeypatch, date(2026, 6, 17))

    result = _run(session_factory, "report", "budget")

    assert "overdue" not in result.output
    assert _budget_rows(result.output)[:3] == [
        ["Food", "2026-05-01", "2026-05-27"],
        ["Food", "2026-05-28", "2026-06-15"],
        ["Food", "2026-06-16", "2026-07-14"],
    ]


def test_a_cap_with_its_own_rule_never_shows_the_marker_and_spending_is_unchanged(session_factory, monkeypatch) -> None:
    _salary_ledger(session_factory, "2026-05-28")
    _pin_today(monkeypatch, date(2026, 6, 17))
    budget = _run(session_factory, "report", "budget").output

    assert budget.count("overdue") == 1
    assert "overdue" not in _run(session_factory, "report", "spending").output
