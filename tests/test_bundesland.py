"""Layer 1 — Bundesland history in kohle/use_cases/bundesland.py (issues 069-070). Design §18.3."""

from datetime import date

import pytest
from sqlalchemy import func

from kohle.domain.domain_errors import InvalidState, NoStartState, UnknownCalendarCode
from kohle.domain.models import START, Operation, OperationGroup, StateEntry
from kohle.use_cases.bundesland import (
    STATES,
    ListStates,
    calendar_lookup,
    validate_state,
)
from tests.calendar_helpers import CALENDARS


def _entries(*pairs: tuple[date, str]) -> list[StateEntry]:
    return [StateEntry(effective_from=on, state=state) for on, state in pairs]


def test_calendar_lookup_start_move_and_future() -> None:
    lookup = calendar_lookup(_entries((START, "BY"), (date(2026, 1, 1), "NI")), CALENDARS).unwrap()
    # 2029-11-01 is a Thursday: All Saints is a holiday in BY only.

    assert lookup(date(2025, 12, 31)).is_closed(date(2029, 11, 1))  # BY: All Saints
    assert not lookup(date(2026, 1, 1)).is_closed(date(2029, 11, 1))  # NI: not a holiday
    assert not lookup(date(2040, 6, 1)).is_closed(date(2029, 11, 1))


def test_calendar_lookup_covers_a_start_only_history() -> None:
    lookup = calendar_lookup(_entries((START, "BY")), CALENDARS).unwrap()

    assert lookup(date(1990, 1, 1)).is_closed(date(2029, 11, 1))


def test_calendar_lookup_refuses_an_empty_history() -> None:
    assert isinstance(calendar_lookup([], CALENDARS).unwrap_err(), NoStartState)


def test_calendar_lookup_refuses_a_dated_only_history() -> None:
    err = calendar_lookup(_entries((date(2026, 1, 1), "NI")), CALENDARS).unwrap_err()

    assert isinstance(err, NoStartState)


def test_calendar_lookup_refuses_a_stored_code_with_no_installed_plugin() -> None:
    err = calendar_lookup(_entries((START, "BY")), {}).unwrap_err()

    assert isinstance(err, UnknownCalendarCode)
    assert str(err) == "unknown workday calendar 'DE-BY'; accepted: no calendar plugin is installed"


def test_calendar_lookup_refuses_an_unknown_subdivision_listing_the_accepted_codes() -> None:
    err = calendar_lookup(_entries((START, "XX")), CALENDARS).unwrap_err()

    assert isinstance(err, UnknownCalendarCode)
    assert str(err).startswith("unknown workday calendar 'DE-XX'; accepted: DE, DE-BB, ")
    assert str(err).endswith("DE-TH")


@pytest.mark.parametrize("code", STATES)
def test_validate_state_accepts_every_bundesland_code(code: str) -> None:
    assert validate_state(code).unwrap() == code


@pytest.mark.parametrize("bad", ["XX", "by", "", 1, None, ["BY"], "Augsburg"])
def test_validate_state_rejects_other_codes_case_and_types(bad: object) -> None:
    err = validate_state(bad).unwrap_err()

    assert isinstance(err, InvalidState)
    assert str(err).endswith(f"expected one of {', '.join(STATES)}")


def test_list_states_is_oldest_first_and_leaves_no_operation_group(session_factory) -> None:
    with session_factory() as s:
        s.add_all(_entries((date(2026, 1, 1), "NI"), (START, "BY")))
        s.commit()

    listed = ListStates(session_factory()).execute().unwrap()

    assert [(e.effective_from, e.state) for e in listed] == [(START, "BY"), (date(2026, 1, 1), "NI")]
    with session_factory() as s:
        assert s.query(func.count(OperationGroup.id)).scalar() == 0
        assert s.query(func.count(Operation.id)).scalar() == 0
