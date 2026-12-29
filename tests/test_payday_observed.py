"""Observed paydays: the salary credit sets the payday (issue 188). Design §2, §3, §5, §13."""

from datetime import date
from decimal import Decimal

import pytest
from click.testing import CliRunner

from kohle.app.cli.cli import cli
from kohle.domain.models import START, CalendarEntry, JournalEntry, JournalLine
from kohle.use_cases.operations import Redo, Undo
from kohle.use_cases.payday import (
    Payday,
    PaydayChange,
    PaydaySource,
    credit_dates,
    next_expected,
    observe,
    paydays,
    previous_payday,
)
from kohle.use_cases.recurrence import parse_recurrence
from kohle.use_cases.workday_calendar import calendar_lookup
from tests.calendar_helpers import CALENDARS

BY = calendar_lookup([CalendarEntry(effective_from=START, code="DE-BY")], CALENDARS).unwrap()
RULE = "last workday"  # 2026-09-30, 10-30, 11-30, 12-30, 2027-01-29, 02-26, 03-31 under DE-BY


def _d(text: str) -> date:
    return date.fromisoformat(text)


def _change(on: date, rule: str, *credits: str, account: int | None = None) -> PaydayChange:
    return PaydayChange(on, parse_recurrence(rule).unwrap(), account, tuple(_d(c) for c in credits))


def _found(history, start: str, end: str) -> list[tuple[str, str, str]]:
    return [(p.on.isoformat(), p.source.value, p.stands_for.isoformat()) for p in paydays(history, BY, _d(start), _d(end))]


def _next(history, after: str) -> tuple[str, str]:
    p = next_expected(history, _d(after), BY)
    return p.on.isoformat(), p.source.value


# L1 -- credit_dates (design §2.1).


def _line(on: str, quantity: str, *, debit: bool, unit: int = 1) -> JournalLine:
    return JournalLine(entry=JournalEntry(entry_date=_d(on)), unit_id=unit, quantity=Decimal(quantity), is_debit=debit)


def test_a_credit_is_a_date_that_nets_above_zero() -> None:
    assert credit_dates([_line("2027-01-15", "2600", debit=False)]) == [_d("2027-01-15")]


def test_a_reversing_pair_nets_to_nothing_so_a_reclassified_credit_is_no_payday() -> None:
    lines = [_line("2027-01-15", "2600", debit=False), _line("2027-01-15", "2600", debit=True)]

    assert credit_dates(lines) == []


def test_a_move_to_a_child_leaves_one_credit() -> None:
    lines = [
        _line("2027-01-15", "2600", debit=False),
        _line("2027-01-15", "2600", debit=True),
        _line("2027-01-15", "2600", debit=False),
    ]

    assert credit_dates(lines) == [_d("2027-01-15")]


def test_two_credits_on_one_day_are_one_date_and_dates_ascend() -> None:
    lines = [
        _line("2027-02-01", "10", debit=False),
        _line("2027-01-15", "2600", debit=False),
        _line("2027-01-15", "50", debit=False),
    ]

    assert credit_dates(lines) == [_d("2027-01-15"), _d("2027-02-01")]


def test_a_debit_alone_is_no_payday() -> None:
    assert credit_dates([_line("2027-02-05", "100", debit=True)]) == []


def test_units_net_separately() -> None:
    lines = [_line("2027-01-15", "5", debit=True, unit=1), _line("2027-01-15", "3", debit=False, unit=2)]

    assert credit_dates(lines) == [_d("2027-01-15")]


# L1 -- observe (design §3.2).


def test_observe_gives_each_entry_only_the_credits_inside_its_own_span() -> None:
    history = [_change(START, RULE, account=5), _change(_d("2027-01-01"), RULE, account=6)]
    credits = {5: [_d("2026-12-22"), _d("2027-01-04")], 6: [_d("2026-12-22"), _d("2027-01-28")]}

    observed = observe(history, credits)

    assert [c.credits for c in observed] == [(_d("2026-12-22"),), (_d("2027-01-28"),)]


def test_observe_leaves_an_entry_without_an_account_alone() -> None:
    history = [_change(START, RULE)]

    assert observe(history, {5: [_d("2026-12-22")]}) == history


# L1 -- the derived paydays (design §3.6, one test per row).


def test_case_1_and_2_no_credit_means_every_rule_date_is_a_payday() -> None:
    for history in ([_change(START, RULE)], [_change(START, RULE, account=5)]):
        assert _found(history, "2026-11-01", "2027-01-31") == [
            ("2026-11-30", "rule", "2026-11-30"), ("2026-12-30", "rule", "2026-12-30"),
            ("2027-01-29", "rule", "2027-01-29"),
        ]  # fmt: skip
        assert _next(history, "2026-12-30") == ("2027-01-29", "rule")


def test_case_3_the_spec_example_a_credit_on_22_december_stands_for_30_december() -> None:
    history = [_change(START, RULE, "2026-11-27", "2026-12-22", account=5)]

    assert _found(history, "2026-09-01", "2027-03-31") == [
        ("2026-09-30", "rule", "2026-09-30"), ("2026-10-30", "rule", "2026-10-30"),
        ("2026-11-27", "observed", "2026-11-30"), ("2026-12-22", "observed", "2026-12-30"),
    ]  # fmt: skip
    assert _next(history, "2026-12-22") == ("2027-01-29", "forecast")  # not 31 December


def test_case_4_a_late_first_salary_stands_for_the_rule_date_before_it() -> None:
    history = [_change(START, RULE, "2027-01-04", account=5)]

    assert _found(history, "2026-11-01", "2027-02-28") == [
        ("2026-11-30", "rule", "2026-11-30"), ("2027-01-04", "observed", "2026-12-30"),
    ]
    assert _next(history, "2027-01-04") == ("2027-01-29", "forecast")


def test_case_5_a_month_without_a_credit_is_not_filled_in() -> None:
    history = [_change(START, RULE, "2026-11-27", "2027-01-28", account=5)]

    assert _found(history, "2026-10-01", "2027-03-31") == [
        ("2026-10-30", "rule", "2026-10-30"),
        ("2026-11-27", "observed", "2026-11-30"), ("2027-01-28", "observed", "2027-01-29"),
    ]  # fmt: skip
    assert _next(history, "2027-01-28") == ("2027-02-26", "forecast")


def test_case_6_two_credits_near_one_rule_date_are_both_paydays_standing_for_it() -> None:
    history = [_change(START, RULE, "2026-12-22", "2026-12-28", account=5)]

    assert _found(history, "2026-12-01", "2027-02-28") == [
        ("2026-12-22", "observed", "2026-12-30"), ("2026-12-28", "observed", "2026-12-30"),
    ]
    assert _next(history, "2026-12-28") == ("2027-01-29", "forecast")


def test_case_9_a_mid_month_credit_pushes_the_forecast_a_month() -> None:
    history = [_change(START, RULE, "2026-12-22", "2027-01-15", account=5)]

    assert _found(history, "2026-12-01", "2027-03-31") == [
        ("2026-12-22", "observed", "2026-12-30"), ("2027-01-15", "observed", "2027-01-29"),
    ]
    assert _next(history, "2027-01-15") == ("2027-02-26", "forecast")


def test_case_10_a_tie_takes_the_earlier_rule_date() -> None:
    history = [_change(START, "day 1", "2027-02-15", account=5)]

    assert _found(history, "2027-01-01", "2027-03-31") == [
        ("2027-01-01", "rule", "2027-01-01"), ("2027-02-15", "observed", "2027-02-01"),
    ]
    assert _next(history, "2027-02-15") == ("2027-03-01", "forecast")


def test_case_11_a_later_entry_with_the_account_leaves_the_earlier_one_rule_only() -> None:
    history = observe(
        [_change(START, RULE), _change(_d("2027-01-01"), RULE, account=5)],
        {5: [_d("2026-12-22"), _d("2027-01-28")]},
    )

    assert _found(history, "2026-12-01", "2027-03-31") == [
        ("2026-12-30", "rule", "2026-12-30"), ("2027-01-28", "observed", "2027-01-29"),
    ]
    assert _next(history, "2027-01-28") == ("2027-02-26", "forecast")


def test_case_12_a_later_entry_without_the_account_stops_observing_the_day_before() -> None:
    history = observe(
        [_change(START, RULE, account=5), _change(_d("2027-03-01"), "last thu")],
        {5: [_d("2026-12-22"), _d("2027-01-28"), _d("2027-02-26"), _d("2027-03-30")]},
    )

    assert _found(history, "2026-12-01", "2027-03-31") == [
        ("2026-12-22", "observed", "2026-12-30"), ("2027-01-28", "observed", "2027-01-29"),
        ("2027-02-26", "observed", "2027-02-26"), ("2027-03-25", "rule", "2027-03-25"),
    ]  # fmt: skip
    assert _next(history, "2027-02-26") == ("2027-03-25", "rule")  # the start span's forecast is past its span


def test_case_13_a_late_credit_across_an_entry_boundary_leaves_both_dates() -> None:
    history = observe(
        [_change(START, RULE), _change(_d("2027-01-01"), RULE, account=5)], {5: [_d("2027-01-04")]}
    )

    assert _found(history, "2026-12-01", "2027-01-31") == [
        ("2026-12-30", "rule", "2026-12-30"), ("2027-01-04", "observed", "2026-12-30"),
    ]


def test_case_14_a_forecast_inside_an_earlier_span_is_not_a_payday() -> None:
    history = [_change(START, RULE, "2026-12-22", account=5), _change(_d("2027-02-01"), "last thu")]

    assert _found(history, "2026-12-01", "2027-02-28") == [
        ("2026-12-22", "observed", "2026-12-30"), ("2027-02-25", "rule", "2027-02-25"),
    ]
    assert _next(history, "2026-12-22") == ("2027-01-29", "forecast")
    assert _next(history, "2027-01-29") == ("2027-02-25", "rule")


def test_previous_payday_skips_forecasts_and_crosses_spans() -> None:
    history = [_change(START, RULE, "2026-11-27", "2026-12-22", account=5), _change(_d("2027-03-01"), "last thu")]

    def prev(before: str) -> tuple[str, str]:
        p = previous_payday(history, _d(before), BY)
        return p.on.isoformat(), p.source.value

    assert prev("2027-03-26") == ("2027-03-25", "rule")
    assert prev("2027-03-25") == ("2026-12-22", "observed")  # 01-29 and 02-26 are forecasts
    assert prev("2026-12-22") == ("2026-11-27", "observed")
    assert prev("2026-11-27") == ("2026-10-30", "rule")


def test_previous_payday_with_no_credit_is_the_last_rule_date() -> None:
    history = [_change(START, RULE), _change(_d("2027-02-01"), "last thu")]

    assert previous_payday(history, _d("2027-02-25"), BY) == Payday(_d("2027-01-29"), PaydaySource.rule, _d("2027-01-29"))
    assert previous_payday(history, _d("2027-01-01"), BY).on == _d("2026-12-30")


def test_stands_for_is_monotone_over_a_run_of_credits() -> None:
    history = [_change(START, RULE, account=5)]
    previous = date.min
    for n in range(1, 400):
        day = date(2026, 1, 1).fromordinal(date(2026, 1, 1).toordinal() + n)
        credited = [PaydayChange(START, history[0].rule, 5, (day,))]
        stood = paydays(credited, BY, day, day)[0].stands_for
        assert stood >= previous
        previous = stood


# L2 / L3 -- a ledger (design §13 188).

PINNED = date(2027, 1, 10)


def _run(session_factory, *args: str):
    return CliRunner().invoke(cli, list(args), obj=session_factory)


def _ok(session_factory, *args: str) -> str:
    result = _run(session_factory, *args)
    assert result.exit_code == 0, result.output
    return result.output


@pytest.fixture
def ledger(session_factory):
    for args in (
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Checking", "--type", "asset"],
        ["account", "add", "Salary", "--type", "income"],
        ["account", "add", "Bonus", "--type", "income"],
        ["account", "add", "Groceries"],
        ["workday-calendar", "set", "--from", "start", "DE-BY"],
        ["payday", "set", "--from", "start", RULE, "--account", "Salary"],
    ):
        _ok(session_factory, *args)
    return session_factory


def _credit(session_factory, on: str, amount: str = "2600", source: str = "Salary") -> None:
    _ok(session_factory, "record", on, "salary", amount, "--from", source, "--to", "Checking")


def _dates(session_factory, *args: str) -> list[tuple[str, str, str]]:
    lines = _ok(session_factory, "payday", "dates", *args).splitlines()[2:]
    return [tuple(line.split()) for line in lines]


def test_the_spec_example_through_the_cli(ledger, pin_today) -> None:
    pin_today(PINNED)
    _credit(ledger, "2026-11-27")
    _credit(ledger, "2026-12-22")

    assert _dates(ledger, "--from", "2026-10-01") == [
        ("2026-10-30", "rule", "2026-10-30"), ("2026-11-27", "observed", "2026-11-30"),
        ("2026-12-22", "observed", "2026-12-30"), ("2027-01-29", "forecast", "2027-01-29"),
    ]  # fmt: skip


def test_the_default_range_is_the_year_to_today_and_ends_with_the_forecast(ledger, pin_today) -> None:
    pin_today(date(2026, 12, 28))
    _credit(ledger, "2026-12-22")

    rows = _dates(ledger)

    assert rows[0] == ("2026-01-30", "rule", "2026-01-30")
    assert rows[-2:] == [("2026-12-22", "observed", "2026-12-30"), ("2027-01-29", "forecast", "2027-01-29")]


def test_a_range_that_does_not_reach_today_has_no_forecast(ledger, pin_today) -> None:
    pin_today(PINNED)
    _credit(ledger, "2026-12-22")

    assert _dates(ledger, "--from", "2026-12-01", "--to", "2026-12-31") == [
        ("2026-12-22", "observed", "2026-12-30"),
    ]


def test_an_empty_range_says_so(ledger, pin_today) -> None:
    pin_today(PINNED)

    assert _ok(ledger, "payday", "dates", "--from", "2026-12-01", "--to", "2026-12-15") == (
        "No payday from 2026-12-01 to 2026-12-15\n"
    )


def test_a_reclassified_credit_stops_being_a_payday(ledger, pin_today) -> None:
    pin_today(PINNED)
    _credit(ledger, "2026-12-22")
    _credit(ledger, "2027-01-04", "300")
    before = [row[0] for row in _dates(ledger, "--from", "2026-12-01")]
    assert before == ["2026-12-22", "2027-01-04", "2027-01-29"]
    # A reclassification is a reversing pair dated the original entry's date.
    _ok(ledger, "record", "2027-01-04", "bonus moved", "300", "--from", "Bonus", "--to", "Salary")

    after = _dates(ledger, "--from", "2026-12-01")

    assert after == [
        ("2026-12-22", "observed", "2026-12-30"), ("2027-01-29", "forecast", "2027-01-29"),
    ]


def test_a_credit_into_a_sibling_account_is_not_observed_and_a_child_is(ledger, pin_today) -> None:
    pin_today(PINNED)
    _ok(ledger, "account", "add", "Base", "--parent", "Salary", "--type", "income")
    _credit(ledger, "2026-12-22", source="Bonus")
    _credit(ledger, "2026-12-23", source="Base")

    assert [row[0] for row in _dates(ledger, "--from", "2026-12-01")] == ["2026-12-23", "2027-01-29"]


def test_undoing_the_credit_removes_the_payday(ledger, pin_today, session_factory) -> None:
    pin_today(PINNED)
    _credit(ledger, "2026-12-22")

    Undo(session_factory()).execute().unwrap()

    assert [row[:2] for row in _dates(ledger, "--from", "2026-12-01")] == [("2026-12-30", "rule"), ("2027-01-29", "forecast")]
    Redo(session_factory()).execute().unwrap()
    assert [row[0] for row in _dates(ledger, "--from", "2026-12-01")] == ["2026-12-22", "2027-01-29"]


def test_credits_recorded_out_of_order_fall_into_place(ledger, pin_today) -> None:
    pin_today(PINNED)
    _credit(ledger, "2026-12-22")
    _credit(ledger, "2026-11-27")

    assert [row[0] for row in _dates(ledger, "--from", "2026-11-01")] == ["2026-11-27", "2026-12-22", "2027-01-29"]


def test_a_debit_never_makes_a_payday(ledger, pin_today) -> None:
    pin_today(PINNED)
    _ok(ledger, "record", "2026-12-22", "clawback", "100", "--from", "Checking", "--to", "Salary")

    assert [row[:2] for row in _dates(ledger, "--from", "2026-12-01")] == [("2026-12-30", "rule"), ("2027-01-29", "forecast")]


def test_a_day_25_payday_needs_no_calendar(session_factory, pin_today) -> None:
    pin_today(PINNED)
    _ok(session_factory, "payday", "set", "--from", "start", "day 25")

    assert _dates(session_factory, "--from", "2026-12-01") == [
        ("2026-12-25", "rule", "2026-12-25"), ("2027-01-25", "forecast", "2027-01-25"),
    ]


def test_a_shifting_rule_without_a_calendar_is_refused(session_factory, pin_today) -> None:
    pin_today(PINNED)
    _ok(session_factory, "payday", "set", "--from", "start", RULE)

    result = _run(session_factory, "payday", "dates")

    assert result.exit_code == 1
    assert result.output.startswith("Error: ")


def test_no_start_payday_is_refused_naming_the_command(session_factory, pin_today) -> None:
    pin_today(PINNED)

    result = _run(session_factory, "payday", "dates")

    assert result.exit_code == 1
    assert "kohle-cli payday set --from start" in result.output


def test_a_future_to_and_a_from_after_to_are_usage_errors_before_any_session_opens(pin_today) -> None:
    pin_today(PINNED)

    def no_session():
        raise AssertionError("a usage error must not open a session")

    for args in (["--to", "2027-02-01"], ["--from", "2026-12-02", "--to", "2026-12-01"]):
        assert CliRunner().invoke(cli, ["payday", "dates", *args], obj=no_session).exit_code == 2
