"""Country-qualified workday-calendar codes (issue 184). Design §5, §13."""

from collections.abc import Sequence
from datetime import date

import pytest
from click.testing import CliRunner
from sqlalchemy import func, select

from kohle.app.cli.cli import cli
from kohle.app.plugins.kohle_german_calendar import GermanCalendarPlugin
from kohle.domain.domain_errors import (
    NoStartCalendar,
    UnknownCalendarCode,
    UnqualifiedCalendarCode,
)
from kohle.domain.models import START, CalendarEntry, Operation, OperationGroup
from kohle.plugin.calendar_plugin import Calendar, CalendarPlugin
from kohle.use_cases.operations import Redo, Undo
from kohle.use_cases.workday_calendar import (
    ListWorkdayCalendar,
    SetWorkdayCalendar,
    accepted_codes,
    calendar_lookup,
    validate_calendar_code,
)
from tests.calendar_helpers import CALENDARS
from tests.test_portfolio_cli import _pin_today, _unset_state_ledger

ALL_DE = [
    "DE", "DE-BB", "DE-BE", "DE-BW", "DE-BY", "DE-HB", "DE-HE", "DE-HH", "DE-MV",
    "DE-NI", "DE-NW", "DE-RP", "DE-SH", "DE-SL", "DE-SN", "DE-ST", "DE-TH",
]  # fmt: skip


class _OpenWeekdays(Calendar):
    def is_closed(self, day: date) -> bool:
        return day.weekday() >= 5


class _FrenchStub(CalendarPlugin):
    @property
    def name(self) -> str:
        return "FR"

    @property
    def subdivisions(self) -> Sequence[str]:
        return ("75",)

    def calendar(self, subdivision: str | None) -> Calendar:
        return _OpenWeekdays()


def _entries(*pairs: tuple[date, str]) -> list[CalendarEntry]:
    return [CalendarEntry(effective_from=on, code=code) for on, code in pairs]


def test_the_german_plugin_accepts_the_country_and_every_land() -> None:
    assert accepted_codes(CALENDARS) == ALL_DE


@pytest.mark.parametrize("code", ALL_DE)
def test_validate_accepts_the_country_and_every_qualified_land(code: str) -> None:
    assert validate_calendar_code(code, CALENDARS).unwrap() == code


def test_a_bare_land_code_is_refused_with_the_qualified_hint() -> None:
    err = validate_calendar_code("BY", CALENDARS).unwrap_err()

    assert isinstance(err, UnqualifiedCalendarCode)
    assert str(err) == "workday calendar 'BY' has no country; write DE-BY"


@pytest.mark.parametrize("bad", ["DE-XX", "FR", "FR-75", "de-by", "", 1, None, ["DE"], "Augsburg", "DE-Augsburg"])
def test_other_codes_are_refused_with_the_accepted_codes_listed(bad: object) -> None:
    err = validate_calendar_code(bad, CALENDARS).unwrap_err()

    assert isinstance(err, UnknownCalendarCode)
    assert str(err) == f"unknown workday calendar {bad!r}; accepted: {', '.join(ALL_DE)}"


@pytest.mark.parametrize("code", ["DE", "DE-BY", "BY", "FR-75"])
def test_with_no_plugin_installed_every_code_is_refused_saying_so(code: str) -> None:
    err = validate_calendar_code(code, {}).unwrap_err()

    assert isinstance(err, UnknownCalendarCode)
    assert str(err) == f"unknown workday calendar {code!r}; accepted: no calendar plugin is installed"


def test_a_second_plugin_adds_its_codes_and_accepts_them() -> None:
    both = {**CALENDARS, "FR": _FrenchStub()}

    assert validate_calendar_code("FR-75", both).unwrap() == "FR-75"
    assert validate_calendar_code("FR", both).unwrap() == "FR"
    assert accepted_codes(both)[-2:] == ["FR", "FR-75"]


def test_calendar_lookup_start_move_and_future() -> None:
    lookup = calendar_lookup(_entries((START, "DE-BY"), (date(2026, 1, 1), "DE-NI")), CALENDARS).unwrap()
    # 2029-11-01 is a Thursday: All Saints is a holiday in BY only.

    assert lookup(date(2025, 12, 31)).is_closed(date(2029, 11, 1))  # BY: All Saints
    assert not lookup(date(2026, 1, 1)).is_closed(date(2029, 11, 1))  # NI: not a holiday
    assert not lookup(date(2040, 6, 1)).is_closed(date(2029, 11, 1))


def test_calendar_lookup_resolves_a_country_alone_to_its_national_calendar() -> None:
    lookup = calendar_lookup(_entries((START, "DE")), CALENDARS).unwrap()

    assert not lookup(date(1990, 1, 1)).is_closed(date(2029, 11, 1))  # All Saints is a Land holiday
    assert lookup(date(1990, 1, 1)).is_closed(date(2026, 10, 3))


def test_calendar_lookup_refuses_an_empty_history() -> None:
    assert isinstance(calendar_lookup([], CALENDARS).unwrap_err(), NoStartCalendar)


def test_calendar_lookup_refuses_a_dated_only_history() -> None:
    err = calendar_lookup(_entries((date(2026, 1, 1), "DE-NI")), CALENDARS).unwrap_err()

    assert isinstance(err, NoStartCalendar)


def test_calendar_lookup_refuses_a_stored_code_with_no_installed_plugin() -> None:
    err = calendar_lookup(_entries((START, "DE-BY")), {}).unwrap_err()

    assert isinstance(err, UnknownCalendarCode)
    assert str(err) == "unknown workday calendar 'DE-BY'; accepted: no calendar plugin is installed"


def test_calendar_lookup_refuses_a_stored_foreign_code_with_no_french_plugin() -> None:
    err = calendar_lookup(_entries((START, "DE-BY"), (date(2027, 1, 1), "FR-75")), CALENDARS).unwrap_err()

    assert isinstance(err, UnknownCalendarCode)
    assert str(err).startswith("unknown workday calendar 'FR-75'; accepted: DE, DE-BB, ")


def test_calendar_lookup_refuses_an_unknown_subdivision_listing_the_accepted_codes() -> None:
    err = calendar_lookup(_entries((START, "DE-XX")), CALENDARS).unwrap_err()

    assert isinstance(err, UnknownCalendarCode)
    assert str(err).startswith("unknown workday calendar 'DE-XX'; accepted: DE, DE-BB, ")
    assert str(err).endswith("DE-TH")


def test_a_bare_stored_code_is_no_longer_read_as_german() -> None:
    err = calendar_lookup(_entries((START, "BY")), CALENDARS).unwrap_err()

    assert isinstance(err, UnknownCalendarCode)


# L2 -- the use cases on a ledger.


def _set(session_factory, on: date, code: str):
    return SetWorkdayCalendar(session_factory()).execute(on, code, calendars=CALENDARS)


def test_set_then_list_is_oldest_first_and_leaves_one_group_per_write(session_factory) -> None:
    _set(session_factory, date(2026, 1, 1), "DE-NI").unwrap()
    _set(session_factory, START, "DE").unwrap()

    listed = ListWorkdayCalendar(session_factory()).execute().unwrap()

    assert [(e.effective_from, e.code) for e in listed] == [(START, "DE"), (date(2026, 1, 1), "DE-NI")]
    with session_factory() as s:
        assert s.query(func.count(OperationGroup.id)).scalar() == 2
        labels = s.scalars(select(OperationGroup.label).order_by(OperationGroup.id)).all()
    assert labels == ["workday-calendar set 2026-01-01 DE-NI", "workday-calendar set start DE"]


def test_set_refuses_an_invalid_code_and_writes_nothing(session_factory) -> None:
    assert isinstance(_set(session_factory, START, "BY").unwrap_err(), UnqualifiedCalendarCode)
    assert isinstance(_set(session_factory, START, "FR-75").unwrap_err(), UnknownCalendarCode)

    with session_factory() as s:
        assert s.query(func.count(OperationGroup.id)).scalar() == 0
        assert s.query(func.count(CalendarEntry.id)).scalar() == 0


def test_a_second_set_on_a_date_replaces_it_as_one_update_and_a_repeat_is_a_no_op(session_factory) -> None:
    _set(session_factory, START, "DE-BY").unwrap()
    _set(session_factory, START, "DE-NW").unwrap()
    _set(session_factory, START, "DE-NW").unwrap()

    listed = ListWorkdayCalendar(session_factory()).execute().unwrap()

    assert [e.code for e in listed] == ["DE-NW"]
    with session_factory() as s:
        assert s.query(func.count(OperationGroup.id)).scalar() == 2
        update = s.scalars(select(Operation).where(Operation.action == "update")).one()
        assert (update.entity_type, update.field, update.state, update.after_state) == (
            "calendar_entries", "code", "DE-BY", "DE-NW",
        )  # fmt: skip


def test_undo_and_redo_of_a_calendar_write_restore_its_code(session_factory) -> None:
    _set(session_factory, START, "DE-BY").unwrap()
    _set(session_factory, START, "DE-NW").unwrap()

    Undo(session_factory()).execute().unwrap()
    assert [e.code for e in ListWorkdayCalendar(session_factory()).execute().unwrap()] == ["DE-BY"]

    Redo(session_factory()).execute().unwrap()
    assert [e.code for e in ListWorkdayCalendar(session_factory()).execute().unwrap()] == ["DE-NW"]


# L3 -- the commands.


def _invoke(session_factory, *args: str):
    return CliRunner().invoke(cli, ["workday-calendar", *args], obj=session_factory)


@pytest.mark.parametrize("code", ["DE-BY", "DE"])
def test_set_accepts_a_qualified_code_and_a_country_alone(session_factory, code: str) -> None:
    result = _invoke(session_factory, "set", "--from", "start", code)

    assert result.exit_code == 0, result.output
    assert result.output == f"Set workday calendar from start to {code}\n"


def test_a_bare_land_code_is_refused_with_the_hint_and_nothing_is_written(session_factory) -> None:
    result = _invoke(session_factory, "set", "--from", "start", "BY")

    assert result.exit_code == 1
    assert result.output == "Error: workday calendar 'BY' has no country; write DE-BY\n"
    assert "No workday calendar recorded" in _invoke(session_factory, "list").output


def test_a_code_with_no_installed_plugin_is_refused_listing_the_accepted_codes(session_factory) -> None:
    result = _invoke(session_factory, "set", "--from", "start", "FR-75")

    assert result.exit_code == 1
    assert result.output.startswith("Error: unknown workday calendar 'FR-75'; accepted: DE, DE-BB, ")
    assert result.output.endswith("DE-TH\n")


def test_the_group_and_set_help_say_it_is_the_employers_calendar_not_the_residence() -> None:
    group = CliRunner().invoke(cli, ["workday-calendar", "--help"])
    set_help = CliRunner().invoke(cli, ["workday-calendar", "set", "--help"])

    assert "employer's payroll calendar" in group.output
    assert "CODE" in set_help.output
    assert "not of where you live" in " ".join(set_help.output.split())
    assert "the first day the calendar applies" in " ".join(set_help.output.split())


def test_list_prints_the_calendar_header(session_factory) -> None:
    _invoke(session_factory, "set", "--from", "start", "DE-BY")

    result = _invoke(session_factory, "list")

    assert [ln.split() for ln in result.output.splitlines()] == [
        ["from", "calendar"], ["------", "----------"], ["start", "DE-BY"],
    ]  # fmt: skip


def test_one_ledger_carries_on_across_a_move_abroad_by_a_dated_entry(session_factory, monkeypatch) -> None:
    plugins = {"DE": GermanCalendarPlugin(), "FR": _FrenchStub()}
    monkeypatch.setattr("kohle.app.cli.cli.load_calendar_plugins", lambda: plugins)
    _pin_today(monkeypatch, date(2028, 2, 20))
    runner = _unset_state_ledger(session_factory)
    assert _invoke(session_factory, "set", "--from", "start", "DE-BY").exit_code == 0
    assert _invoke(session_factory, "set", "--from", "2027-01-01", "FR-75").exit_code == 0
    assert runner.invoke(cli, ["payday", "set", "--from", "start", "last workday"], obj=session_factory).exit_code == 0

    def salary_days(year: int) -> list[str]:
        result = runner.invoke(
            cli,
            ["report", "net-worth-history", "--from", f"{year}-12-01", "--to", f"{year}-12-31", "--role", "salary"],
            obj=session_factory,
        )
        assert result.exit_code == 0, result.output
        return [ln.split()[0] for ln in result.output.splitlines()[2:] if ln.split()[-1] == "salary"]

    # 2026-12-31 is closed under DE-BY (the banks' closing), so pay moves to the 30th.
    # 2027-12-31 is a Friday and open under the stub FR calendar.
    assert salary_days(2026) == ["2026-12-30"]
    assert salary_days(2027) == ["2027-12-31"]


def test_without_the_french_plugin_the_move_is_refused_and_nothing_is_written(session_factory) -> None:
    assert _invoke(session_factory, "set", "--from", "start", "DE-BY").exit_code == 0
    with session_factory() as s:
        before = s.query(func.count(OperationGroup.id)).scalar()

    result = _invoke(session_factory, "set", "--from", "2027-01-01", "FR-75")

    assert result.exit_code == 1
    with session_factory() as s:
        assert s.query(func.count(OperationGroup.id)).scalar() == before
