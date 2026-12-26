"""Bundesland codes and the effective-dated history (design §7.3)."""

from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from datetime import date

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    InvalidState,
    NoStartState,
    StateError,
    UnknownCalendarCode,
)
from kohle.domain.models import START, StateEntry
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.plugin.calendar_plugin import Calendar, CalendarPlugin
from kohle.services.state_services import (
    list_state_entries_service,
    put_state_entry_service,
)

# Written out because `holidays.Germany.subdivisions` also lists "Augsburg",
# a city, which is not a Bundesland.
STATES = (
    "BB", "BE", "BW", "BY", "HB", "HE", "HH", "MV",
    "NI", "NW", "RP", "SH", "SL", "SN", "ST", "TH",
)


def validate_state(value: object) -> Result[str, InvalidState]:
    if isinstance(value, str) and value in STATES:
        return Result.ok(value)
    return Result.err(InvalidState(value, STATES))


def calendar_lookup(
    entries: Sequence[StateEntry], calendars: Mapping[str, CalendarPlugin]
) -> Result[Callable[[date], Calendar], NoStartState | UnknownCalendarCode]:
    """`entries` oldest first, as list_state_entries_service returns them.
    Err unless the first entry is START, or when a stored code has no installed
    plugin or an unknown subdivision. Every entry is resolved up front, so the
    refusal does not depend on which dates a query reaches."""
    if not entries or entries[0].effective_from != START:
        return Result.err(NoStartState())
    resolved: list[Calendar] = []
    for entry in entries:
        # Stored codes are bare Bundesland codes until the calendar-codes migration.
        code = f"DE-{entry.state}"
        country, _, subdivision = code.partition("-")
        plugin = calendars.get(country)
        if plugin is None or (subdivision and subdivision not in plugin.subdivisions):
            return Result.err(UnknownCalendarCode(code, _accepted_codes(calendars)))
        resolved.append(plugin.calendar(subdivision or None))
    froms = [e.effective_from for e in entries]
    return Result.ok(lambda day: resolved[bisect_right(froms, day) - 1])


def _accepted_codes(calendars: Mapping[str, CalendarPlugin]) -> list[str]:
    return [
        code
        for plugin in calendars.values()
        for code in (plugin.name, *(f"{plugin.name}-{sub}" for sub in plugin.subdivisions))
    ]


class MoveState(UnitOfWork[StateEntry, StateError]):
    def execute(self, effective_from: date, state: object) -> Result[StateEntry, StateError]:
        valid = validate_state(state)
        if valid.is_err:
            return Result.err(valid.unwrap_err())
        code = valid.unwrap()

        def use_case(ctx: DbTransactionContext) -> Result[StateEntry, StateError]:
            since = "start" if effective_from == START else effective_from.isoformat()
            ctx.label = f"workday-calendar set {since} {code}"
            return put_state_entry_service(ctx, effective_from, code)

        return self._run(use_case)


class ListStates(UnitOfWork[list[StateEntry], StateError]):
    def execute(self) -> Result[list[StateEntry], StateError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[StateEntry], StateError]:
            return list_state_entries_service(ctx)

        return self._run(use_case)
