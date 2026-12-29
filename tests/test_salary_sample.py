"""The `salary` sample comes from the payday history (issue 186). Design §9, §10, §13."""

from datetime import date

import pytest
from click.testing import CliRunner
from sqlalchemy.orm import Session

from kohle.app.cli.cli import cli
from kohle.domain.domain_errors import SalaryIsPayday
from kohle.domain.models import START, CalendarEntry, PaydayEntry
from kohle.use_cases.payday import PaydayChange
from kohle.use_cases.recurrence import parse_recurrence
from kohle.use_cases.reporting import HistoryReport, NetWorthHistory
from kohle.use_cases.sampling import (
    Role,
    Sample,
    parse_sampling_rules,
    sample_dates,
)
from kohle.use_cases.workday_calendar import calendar_lookup
from tests.calendar_helpers import CALENDARS
from tests.test_portfolio_cli import _ledger, _pin_today

NOTE = (
    'No salary rows: no payday is recorded from the start; add one with '
    '`kohle-cli payday set --from start "<rule>"`'
)


def _by():
    return calendar_lookup([CalendarEntry(effective_from=START, code="DE-BY")], CALENDARS).unwrap()


def _change(on: date, rule: str) -> PaydayChange:
    return PaydayChange(on, parse_recurrence(rule).unwrap())


MID_MONTH = parse_sampling_rules("mid-month: day 15").unwrap()


def test_salary_in_the_sampling_list_is_refused_with_the_payday_hint() -> None:
    err = parse_sampling_rules("mid-month: day 15; salary: last workday").unwrap_err()

    assert isinstance(err, SalaryIsPayday)
    assert str(err) == (
        "the salary rows are taken on each payday, not from the sampling list; "
        'set payday with `kohle-cli payday set --from <start|YYYY-MM-DD> "<rule>"`'
    )


def test_the_role_list_names_only_mid_month() -> None:
    assert "roles: mid-month" in str(parse_sampling_rules("pay: day 1").unwrap_err())
    assert "with role mid-month" in str(parse_sampling_rules("").unwrap_err())


def test_salary_samples_land_on_the_paydays_and_mid_month_on_its_rule() -> None:
    samples = sample_dates(MID_MONTH, [_change(START, "last workday")], _by(), date(2026, 10, 1), date(2026, 10, 31))

    assert samples == [
        Sample(date(2026, 10, 15), (Role.mid_month,)),
        Sample(date(2026, 10, 30), (Role.salary,)),
        Sample(date(2026, 10, 31), ()),
    ]


def test_a_payday_and_a_mid_month_date_on_one_day_make_one_sample() -> None:
    samples = sample_dates(MID_MONTH, [_change(START, "day 15")], _by(), date(2026, 5, 1), date(2026, 5, 15))

    assert samples == [Sample(date(2026, 5, 15), (Role.mid_month, Role.salary))]


def test_an_empty_payday_history_gives_mid_month_samples_only() -> None:
    samples = sample_dates(MID_MONTH, [], _by(), date(2026, 10, 1), date(2026, 10, 31))

    assert samples == [Sample(date(2026, 10, 15), (Role.mid_month,)), Sample(date(2026, 10, 31), ())]


def test_a_payday_change_moves_the_salary_samples_from_its_date_on() -> None:
    history = [_change(START, "last workday"), _change(date(2027, 2, 1), "last thu")]

    samples = sample_dates(MID_MONTH, history, _by(), date(2027, 1, 20), date(2027, 2, 28))

    assert [s.on for s in samples if Role.salary in s.roles] == [date(2027, 1, 29), date(2027, 2, 25)]


@pytest.fixture
def ledger(session: Session, people_root, start_state) -> None:
    return None


def test_no_payday_gives_mid_month_rows_and_payday_missing(session: Session, ledger) -> None:
    report = NetWorthHistory(session).execute(date(2026, 2, 1), date(2026, 2, 28), 7, calendars=CALENDARS).unwrap()

    assert isinstance(report, HistoryReport)
    assert report.payday_missing is True
    assert [(r.on, r.roles) for r in report.rows] == [(date(2026, 2, 15), (Role.mid_month,)), (date(2026, 2, 28), ())]


def test_a_dated_only_payday_history_counts_as_missing(session: Session, ledger) -> None:
    session.add(PaydayEntry(effective_from=date(2026, 1, 1), rule="last workday"))
    session.commit()

    report = NetWorthHistory(session).execute(date(2026, 2, 1), date(2026, 2, 28), 7, calendars=CALENDARS).unwrap()

    assert report.payday_missing is True
    assert all(Role.salary not in r.roles for r in report.rows)


def test_a_start_payday_gives_salary_rows_and_no_note(session: Session, ledger, start_payday) -> None:
    report = NetWorthHistory(session).execute(date(2026, 2, 1), date(2026, 2, 28), 7, calendars=CALENDARS).unwrap()

    assert report.payday_missing is False
    assert [(r.on, r.roles) for r in report.rows] == [
        (date(2026, 2, 15), (Role.mid_month,)), (date(2026, 2, 27), (Role.salary,)), (date(2026, 2, 28), ()),
    ]


def test_role_salary_with_no_payday_keeps_only_the_to_row(session: Session, ledger) -> None:
    report = NetWorthHistory(session).execute(
        date(2026, 2, 1), date(2026, 2, 28), 7, Role.salary, calendars=CALENDARS
    ).unwrap()

    assert report.payday_missing is True
    assert [r.on for r in report.rows] == [date(2026, 2, 28)]


def _history(runner: CliRunner, session_factory, *args: str):
    return runner.invoke(cli, ["report", "net-worth-history", *args], obj=session_factory)


def test_the_cli_prints_the_note_after_the_table_when_no_payday_is_recorded(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))
    runner = _ledger(session_factory)

    result = _history(runner, session_factory, "--from", "2026-10-01", "--to", "2026-10-31")

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[-1] == NOTE
    assert [ln.split()[0] for ln in lines[2:-1]] == ["2026-10-15", "2026-10-31"]


def test_the_cli_prints_the_note_with_role_salary_too(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))
    runner = _ledger(session_factory)

    result = _history(runner, session_factory, "--from", "2026-10-01", "--to", "2026-10-31", "--role", "salary")

    lines = result.output.splitlines()
    assert result.exit_code == 0, result.output
    assert lines[-1] == NOTE
    assert [ln.split()[0] for ln in lines[2:-1]] == ["2026-10-31"]


def test_the_cli_prints_no_note_once_a_payday_is_recorded(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))
    runner = _ledger(session_factory)
    assert runner.invoke(cli, ["payday", "set", "--from", "start", "last workday"], obj=session_factory).exit_code == 0

    result = _history(runner, session_factory, "--from", "2026-10-01", "--to", "2026-10-31")

    assert "No salary rows" not in result.output
    assert [ln.split()[-1] for ln in result.output.splitlines()[2:]] == ["mid-month", "salary", "-"]


def test_sampling_set_refuses_salary_naming_payday_set_and_writes_nothing(session_factory) -> None:
    result = CliRunner().invoke(
        cli, ["net-worth-sampling", "set", "mid-month: day 15; salary: last workday"], obj=session_factory
    )

    assert result.exit_code != 0
    assert "kohle-cli payday set" in result.output


# Observed paydays (issue 190). Design §7.


def _salary_samples(history, start: date, end: date) -> list[date]:
    return [s.on for s in sample_dates(MID_MONTH, history, _by(), start, end) if Role.salary in s.roles]


def _observed(on: date, rule: str, *credits: date) -> PaydayChange:
    return PaydayChange(on, parse_recurrence(rule).unwrap(), 1, credits)


def test_the_salary_sample_follows_credits_and_skips_forecasts() -> None:
    history = [_observed(START, "last workday", date(2026, 11, 27), date(2026, 12, 22), date(2027, 1, 28))]

    assert _salary_samples(history, date(2026, 9, 1), date(2027, 1, 31)) == [
        date(2026, 9, 30), date(2026, 10, 30), date(2026, 11, 27), date(2026, 12, 22), date(2027, 1, 28),
    ]


def test_no_sample_on_a_passed_forecast() -> None:
    history = [_observed(START, "last workday", date(2026, 11, 27), date(2026, 12, 22))]

    assert _salary_samples(history, date(2026, 12, 23), date(2027, 2, 28)) == []


def _run(session_factory, *args: str):
    result = CliRunner().invoke(cli, list(args), obj=session_factory)
    assert result.exit_code == 0, result.output
    return result.output


@pytest.fixture
def salary_ledger(session_factory, monkeypatch):
    _pin_today(monkeypatch, date(2027, 2, 10))
    _ledger(session_factory)
    for args in (
        ["account", "add", "Checking", "--type", "asset"],
        ["account", "add", "Salary", "--type", "income"],
        ["account", "add", "Bonus", "--type", "income"],
        ["payday", "set", "--from", "start", "last workday", "--account", "Salary"],
        ["record", "2026-11-27", "salary", "2600", "--from", "Salary", "--to", "Checking"],
        ["record", "2026-12-22", "salary", "2600", "--from", "Salary", "--to", "Checking"],
    ):
        _run(session_factory, *args)
    return session_factory


def _salary_rows(session_factory) -> list[str]:
    out = _run(
        session_factory, "report", "net-worth-history", "--role", "salary", "--from", "2026-10-01", "--to", "2027-01-31"
    )
    return [ln.split()[0] for ln in out.splitlines()[2:]]


def test_role_salary_rows_sit_on_the_credits_with_an_account(salary_ledger) -> None:
    assert _salary_rows(salary_ledger) == ["2026-10-30", "2026-11-27", "2026-12-22", "2027-01-31"]


def test_a_reclassified_credit_loses_its_sample_and_the_rule_dates_after_the_last_credit_are_forecasts(salary_ledger) -> None:
    # A reclassification is a reversing pair dated the original entry's date.
    _run(salary_ledger, "record", "2026-12-22", "moved", "2600", "--from", "Bonus", "--to", "Salary")

    assert _salary_rows(salary_ledger) == ["2026-10-30", "2026-11-27", "2027-01-31"]
