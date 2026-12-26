"""The payday history: dated rules and the dates they land on (design §7)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    InvalidRecurrence,
    NoStartPayday,
    PaydayError,
    PaydayWriteError,
)
from kohle.domain.models import START, PaydayEntry
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.plugin.calendar_plugin import Calendar
from kohle.services.payday_services import (
    list_payday_entries_service,
    put_payday_entry_service,
)
from kohle.use_cases.recurrence import (
    Recurrence,
    next_occurrence,
    occurrences,
    parse_recurrence,
    render_recurrence,
)


@dataclass(frozen=True, slots=True)
class PaydayRule:
    """The cap rule text `payday`: a period runs from one payday to the day before the next."""


@dataclass(frozen=True, slots=True)
class PaydayChange:
    effective_from: date
    rule: Recurrence


def payday_history(entries: Sequence[PaydayEntry]) -> Result[list[PaydayChange], NoStartPayday | InvalidRecurrence]:
    """`entries` oldest first, as list_payday_entries_service returns them.
    Err unless the first entry is START."""
    if not entries or entries[0].effective_from != START:
        return Result.err(NoStartPayday())
    history: list[PaydayChange] = []
    for entry in entries:
        parsed = parse_recurrence(entry.rule)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        history.append(PaydayChange(entry.effective_from, parsed.unwrap()))
    return Result.ok(history)


def paydays(
    history: Sequence[PaydayChange], calendar_on: Callable[[date], Calendar], start: date, end: date
) -> list[date]:
    """Every payday in [start, end], ascending. An entry owns the dates its rule
    lands on from its own from-date to the day before the next entry's. The
    query's `start` clamps the first span so nothing walks from `date.min`."""
    found: list[date] = []
    for i, change in enumerate(history):
        last = history[i + 1].effective_from - timedelta(days=1) if i + 1 < len(history) else end
        found += occurrences(change.rule, max(start, change.effective_from), min(end, last), calendar_on)
    return found


def next_payday(history: Sequence[PaydayChange], after: date, calendar_on: Callable[[date], Calendar]) -> date:
    """The first payday strictly after `after`, across entries."""
    for i, change in enumerate(history):
        last = history[i + 1].effective_from - timedelta(days=1) if i + 1 < len(history) else None
        if last is not None and last <= after:
            continue
        # `date.min - 1 day` is never computed: only a dated entry can sit after `after`.
        floor = after if change.effective_from == START else max(after, change.effective_from - timedelta(days=1))
        found = next_occurrence(change.rule, floor, calendar_on)
        if last is None or found <= last:
            return found
    raise AssertionError("the last entry is open-ended")


class SetPayday(UnitOfWork[PaydayEntry, PaydayWriteError]):
    def execute(
        self, effective_from: date, rule: str, employer: str | None
    ) -> Result[PaydayEntry, PaydayWriteError]:
        parsed = parse_recurrence(rule)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        canonical = render_recurrence(parsed.unwrap())

        def use_case(ctx: DbTransactionContext) -> Result[PaydayEntry, PaydayWriteError]:
            since = "start" if effective_from == START else effective_from.isoformat()
            suffix = f" --employer {employer}" if employer is not None else ""
            ctx.label = f"payday set {since} {canonical}{suffix}"
            return put_payday_entry_service(ctx, effective_from, canonical, employer)

        return self._run(use_case)


class ListPaydays(UnitOfWork[list[PaydayEntry], PaydayError]):
    def execute(self) -> Result[list[PaydayEntry], PaydayError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[PaydayEntry], PaydayError]:
            return list_payday_entries_service(ctx)

        return self._run(use_case)
