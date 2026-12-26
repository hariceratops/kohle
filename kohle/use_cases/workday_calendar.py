"""Workday-calendar codes and the effective-dated history (design §2.5, §5)."""

from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from datetime import date

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    CalendarError,
    NoStartCalendar,
    UnknownCalendarCode,
    UnqualifiedCalendarCode,
)
from kohle.domain.models import START, CalendarEntry
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.plugin.calendar_plugin import Calendar, CalendarPlugin
from kohle.services.calendar_services import (
    list_calendar_entries_service,
    put_calendar_entry_service,
)


def accepted_codes(calendars: Mapping[str, CalendarPlugin]) -> list[str]:
    return [
        code
        for plugin in calendars.values()
        for code in (plugin.name, *(f"{plugin.name}-{sub}" for sub in plugin.subdivisions))
    ]


def validate_calendar_code(
    value: object, calendars: Mapping[str, CalendarPlugin]
) -> Result[str, UnknownCalendarCode | UnqualifiedCalendarCode]:
    accepted = accepted_codes(calendars)
    if isinstance(value, str) and value in accepted:
        return Result.ok(value)
    if isinstance(value, str):
        qualified = [f"{p.name}-{value}" for p in calendars.values() if value in p.subdivisions]
        if qualified:
            return Result.err(UnqualifiedCalendarCode(value, qualified))
    return Result.err(UnknownCalendarCode(value, accepted))


def calendar_lookup(
    entries: Sequence[CalendarEntry], calendars: Mapping[str, CalendarPlugin]
) -> Result[Callable[[date], Calendar], NoStartCalendar | UnknownCalendarCode]:
    """`entries` oldest first, as list_calendar_entries_service returns them.
    Err unless the first entry is START, or when a stored code has no installed
    plugin or an unknown subdivision. Every entry is resolved up front, so the
    refusal does not depend on which dates a query reaches."""
    if not entries or entries[0].effective_from != START:
        return Result.err(NoStartCalendar())
    resolved: list[Calendar] = []
    for entry in entries:
        country, _, subdivision = entry.code.partition("-")
        plugin = calendars.get(country)
        if plugin is None or (subdivision and subdivision not in plugin.subdivisions):
            return Result.err(UnknownCalendarCode(entry.code, accepted_codes(calendars)))
        resolved.append(plugin.calendar(subdivision or None))
    froms = [e.effective_from for e in entries]
    return Result.ok(lambda day: resolved[bisect_right(froms, day) - 1])


class SetWorkdayCalendar(UnitOfWork[CalendarEntry, CalendarError]):
    def execute(
        self, effective_from: date, code: object, *, calendars: Mapping[str, CalendarPlugin]
    ) -> Result[CalendarEntry, CalendarError]:
        valid = validate_calendar_code(code, calendars)
        if valid.is_err:
            return Result.err(valid.unwrap_err())
        checked = valid.unwrap()

        def use_case(ctx: DbTransactionContext) -> Result[CalendarEntry, CalendarError]:
            since = "start" if effective_from == START else effective_from.isoformat()
            ctx.label = f"workday-calendar set {since} {checked}"
            return put_calendar_entry_service(ctx, effective_from, checked)

        return self._run(use_case)


class ListWorkdayCalendar(UnitOfWork[list[CalendarEntry], CalendarError]):
    def execute(self) -> Result[list[CalendarEntry], CalendarError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[CalendarEntry], CalendarError]:
            return list_calendar_entries_service(ctx)

        return self._run(use_case)
