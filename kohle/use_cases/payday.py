"""The payday history: dated rules and the dates they land on (design §7)."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    InvalidRecurrence,
    NoStartPayday,
    NotASalaryAccount,
    PaydayDatesError,
    PaydayError,
    PaydayReadError,
    PaydayWriteError,
)
from kohle.domain.models import START, Account, AccountType, JournalLine, PaydayEntry
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.plugin.calendar_plugin import Calendar, CalendarPlugin
from kohle.services.account_services import (
    descendant_account_ids_service,
    list_accounts_service,
)
from kohle.services.calendar_services import list_calendar_entries_service
from kohle.services.journal_services import account_lines_service
from kohle.services.payday_services import (
    list_payday_entries_service,
    put_payday_entry_service,
)
from kohle.use_cases.accounts import UNCLASSIFIED_INCOME
from kohle.use_cases.recurrence import (
    Recurrence,
    next_occurrence,
    occurrences,
    parse_recurrence,
    previous_occurrence,
    render_recurrence,
    shifts,
)
from kohle.use_cases.workday_calendar import calendar_lookup


@dataclass(frozen=True, slots=True)
class PaydayRule:
    """The cap rule text `payday`: a period runs from one payday to the day before the next."""


class PaydaySource(Enum):
    observed = "observed"
    rule = "rule"
    forecast = "forecast"


@dataclass(frozen=True, slots=True)
class PaydayChange:
    effective_from: date
    rule: Recurrence
    account_id: int | None = None
    # The entry's credit dates inside its own span, ascending. Empty for an
    # entry without an account, or with one that saw no credit there.
    credits: tuple[date, ...] = ()


@dataclass(frozen=True, slots=True)
class Payday:
    on: date
    source: PaydaySource
    stands_for: date  # a rule payday or a forecast stands for itself


def payday_history(entries: Sequence[PaydayEntry]) -> Result[list[PaydayChange], NoStartPayday | InvalidRecurrence]:
    """`entries` oldest first, as list_payday_entries_service returns them.
    Err unless the first entry is START. The history is unobserved: `credits`
    stays empty until `observe` fills it."""
    if not entries or entries[0].effective_from != START:
        return Result.err(NoStartPayday())
    history: list[PaydayChange] = []
    for entry in entries:
        parsed = parse_recurrence(entry.rule)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        history.append(PaydayChange(entry.effective_from, parsed.unwrap(), entry.account_id))
    return Result.ok(history)


def credit_dates(lines: Iterable[JournalLine]) -> list[date]:
    """Ascending dates on which `lines` net to a credit in some unit. A
    correction is a reversing pair dated the original entry's date, so a line
    reclassified away nets to nothing on its date."""
    net: dict[tuple[date, int], Decimal] = defaultdict(Decimal)
    for line in lines:
        net[(line.entry.entry_date, line.unit_id)] += -line.quantity if line.is_debit else line.quantity
    return sorted({day for (day, _), total in net.items() if total > 0})


def _spans(history: Sequence[PaydayChange]) -> Iterator[tuple[PaydayChange, date, date | None]]:
    """Each entry with its first day and its last (None: open-ended)."""
    for i, change in enumerate(history):
        last = history[i + 1].effective_from - timedelta(days=1) if i + 1 < len(history) else None
        yield change, change.effective_from, last


def observe(history: Sequence[PaydayChange], credits: Mapping[int, Sequence[date]]) -> list[PaydayChange]:
    """Each entry with an account gets the credit dates of that account that fall inside its span."""
    observed: list[PaydayChange] = []
    for change, first, last in _spans(history):
        if change.account_id is None:
            observed.append(change)
            continue
        inside = tuple(d for d in credits.get(change.account_id, ()) if d >= first and (last is None or d <= last))
        observed.append(replace(change, credits=inside))
    return observed


def _span_of(history: Sequence[PaydayChange], day: date) -> tuple[PaydayChange, date, date | None]:
    return next(span for span in _spans(history) if span[1] <= day and (span[2] is None or day <= span[2]))


def _stands_for(rule: Recurrence, day: date, calendar_on: Callable[[date], Calendar]) -> date:
    """The entry's own rule date nearest `day`, on either side; a tie takes the earlier."""
    before = previous_occurrence(rule, day + timedelta(days=1), calendar_on)
    after = next_occurrence(rule, day - timedelta(days=1), calendar_on)
    return before if day - before <= after - day else after


def _rule_payday(day: date) -> Payday:
    return Payday(day, PaydaySource.rule, day)


def _floor(first: date, after: date) -> date:
    # `date.min - 1 day` is never computed: only a dated entry can sit after `after`.
    return after if first == START else max(after, first - timedelta(days=1))


def paydays(
    history: Sequence[PaydayChange], calendar_on: Callable[[date], Calendar], start: date, end: date
) -> list[Payday]:
    """The observed and rule paydays in [start, end], ascending; no forecasts.
    The query's `start` clamps the first span so nothing walks from `date.min`."""
    found: list[Payday] = []
    for change, first, last in _spans(history):
        lo = max(start, first)
        hi = end if last is None else min(end, last)
        if lo > hi:
            continue
        if not change.credits:
            found += [_rule_payday(d) for d in occurrences(change.rule, lo, hi, calendar_on)]
            continue
        fallback_end = min(hi, _stands_for(change.rule, change.credits[0], calendar_on) - timedelta(days=1))
        if lo <= fallback_end:
            found += [_rule_payday(d) for d in occurrences(change.rule, lo, fallback_end, calendar_on)]
        found += [
            Payday(c, PaydaySource.observed, _stands_for(change.rule, c, calendar_on))
            for c in change.credits
            if lo <= c <= hi
        ]
    return found


def next_expected(history: Sequence[PaydayChange], after: date, calendar_on: Callable[[date], Calendar]) -> Payday:
    """The first payday or forecast strictly after `after`."""
    for change, first, last in _spans(history):
        if last is not None and last <= after:
            continue
        floor = _floor(first, after)
        fallback = next_occurrence(change.rule, floor, calendar_on)
        if not change.credits:
            if last is None or fallback <= last:
                return _rule_payday(fallback)
            continue
        if fallback < _stands_for(change.rule, change.credits[0], calendar_on) and (last is None or fallback <= last):
            return _rule_payday(fallback)
        credit = next((c for c in change.credits if c > after), None)
        if credit is not None:
            return Payday(credit, PaydaySource.observed, _stands_for(change.rule, credit, calendar_on))
        b = _stands_for(change.rule, change.credits[-1], calendar_on)
        forecast = next_occurrence(change.rule, _floor(first, max(after, b)), calendar_on)
        if last is None or forecast <= last:
            return Payday(forecast, PaydaySource.forecast, forecast)
    raise AssertionError("the last entry is open-ended")


def previous_payday(history: Sequence[PaydayChange], before: date, calendar_on: Callable[[date], Calendar]) -> Payday:
    """The last observed or rule payday strictly before `before`; forecasts are skipped."""
    for change, first, last in reversed(list(_spans(history))):
        if first >= before:
            continue
        bound = before if last is None else min(before, last + timedelta(days=1))
        if not change.credits:
            found = previous_occurrence(change.rule, bound, calendar_on)
            if found >= first:
                return _rule_payday(found)
            continue
        credit = next((c for c in reversed(change.credits) if c < before), None)
        if credit is not None:
            return Payday(credit, PaydaySource.observed, _stands_for(change.rule, credit, calendar_on))
        a = _stands_for(change.rule, change.credits[0], calendar_on)
        found = previous_occurrence(change.rule, min(bound, a), calendar_on)
        if found >= first:
            return _rule_payday(found)
    raise AssertionError("the start entry reaches back to the first date")


@dataclass(frozen=True, slots=True)
class Boundary:
    next_start: date  # the period ends the day before
    overdue_since: date | None  # the forecast that passed with no payday


def payday_boundary(
    history: Sequence[PaydayChange], after: date, today: date, calendar_on: Callable[[date], Calendar]
) -> Boundary:
    """Where the period running after `after` ends: the next payday, the forecast
    while none has come, or today once the forecast has passed."""
    expected = next_expected(history, after, calendar_on)
    if expected.source is not PaydaySource.forecast or expected.on > today:
        return Boundary(expected.on, None)
    # A passed forecast never becomes a boundary itself; a payday by today closes the period there.
    following = expected
    while following.source is PaydaySource.forecast and following.on <= today:
        following = next_expected(history, following.on, calendar_on)
    if following.source is not PaydaySource.forecast and following.on <= today:
        return Boundary(following.on, None)
    return Boundary(today + timedelta(days=1), expected.on)


def observed_payday_history(ctx: DbTransactionContext) -> Result[list[PaydayChange], PaydayReadError]:
    """The payday history with each salary account's credit dates read from the
    live journal; the one place the derivation meets storage."""
    entries_res = list_payday_entries_service(ctx)
    if entries_res.is_err:
        return Result.err(entries_res.unwrap_err())
    history_res = payday_history(entries_res.unwrap())
    if history_res.is_err:
        return Result.err(history_res.unwrap_err())
    history = history_res.unwrap()
    credits: dict[int, list[date]] = {}
    for account_id in sorted({c.account_id for c in history if c.account_id is not None}):
        ids_res = descendant_account_ids_service(ctx, account_id)
        if ids_res.is_err:
            return Result.err(ids_res.unwrap_err())
        lines_res = account_lines_service(ctx, ids_res.unwrap())
        if lines_res.is_err:
            return Result.err(lines_res.unwrap_err())
        credits[account_id] = credit_dates(lines_res.unwrap())
    return Result.ok(observe(history, credits))


def check_salary_account(accounts: Sequence[Account], name: str) -> Result[Account, NotASalaryAccount]:
    """Checks in this order so each message names the real problem: Unclassified
    Income is an income account too."""
    accepted = sorted(a.name for a in accounts if a.type == AccountType.income and a.name != UNCLASSIFIED_INCOME)

    def refuse(problem: str) -> Result[Account, NotASalaryAccount]:
        return Result.err(NotASalaryAccount(name, problem, accepted))

    account = next((a for a in accounts if a.name == name), None)
    if account is None:
        return refuse("no such account")
    if name == UNCLASSIFIED_INCOME:
        return refuse("it holds income no rule has classified yet; classify the salary to an income account of its own")
    if account.type != AccountType.income:
        return refuse(f"it is an {account.type.value} account")
    return Result.ok(account)


class SetPayday(UnitOfWork[PaydayEntry, PaydayWriteError]):
    def execute(
        self, effective_from: date, rule: str, employer: str | None, account: str | None
    ) -> Result[PaydayEntry, PaydayWriteError]:
        parsed = parse_recurrence(rule)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        canonical = render_recurrence(parsed.unwrap())

        def use_case(ctx: DbTransactionContext) -> Result[PaydayEntry, PaydayWriteError]:
            account_id = None
            if account is not None:
                accounts_res = list_accounts_service(ctx)
                if accounts_res.is_err:
                    return Result.err(accounts_res.unwrap_err())
                checked = check_salary_account(accounts_res.unwrap(), account)
                if checked.is_err:
                    return Result.err(checked.unwrap_err())
                account_id = checked.unwrap().id
            since = "start" if effective_from == START else effective_from.isoformat()
            suffix = f" --employer {employer}" if employer is not None else ""
            suffix += f" --account {account}" if account is not None else ""
            ctx.label = f"payday set {since} {canonical}{suffix}"
            return put_payday_entry_service(ctx, effective_from, canonical, employer, account_id)

        return self._run(use_case)


class ListPaydayDates(UnitOfWork[list[Payday], PaydayDatesError]):
    def execute(
        self, start: date, end: date, today: date, *, calendars: Mapping[str, CalendarPlugin]
    ) -> Result[list[Payday], PaydayDatesError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[Payday], PaydayDatesError]:
            history_res = observed_payday_history(ctx)
            if history_res.is_err:
                return Result.err(history_res.unwrap_err())
            history = history_res.unwrap()
            entries_res = list_calendar_entries_service(ctx)
            if entries_res.is_err:
                return Result.err(entries_res.unwrap_err())
            lookup_res = calendar_lookup(entries_res.unwrap(), calendars)
            if lookup_res.is_err and any(shifts(c.rule) for c in history):
                return Result.err(lookup_res.unwrap_err())
            # Only a shifting kind calls calendar_on, and with no start entry the refusal above ruled those out.
            calendar_on = lambda day: lookup_res.unwrap()(day)
            found = paydays(history, calendar_on, start, end)
            if end == today:
                latest = previous_payday(history, today + timedelta(days=1), calendar_on)
                upcoming = next_expected(history, latest.on, calendar_on)
                if upcoming.source is PaydaySource.rule:
                    upcoming = Payday(upcoming.on, PaydaySource.forecast, upcoming.stands_for)
                found.append(upcoming)
            return Result.ok(found)

        return self._run(use_case)


class ObservedPaydays(UnitOfWork[frozenset[date], PaydayReadError]):
    def execute(self) -> Result[frozenset[date], PaydayReadError]:
        def use_case(ctx: DbTransactionContext) -> Result[frozenset[date], PaydayReadError]:
            history_res = observed_payday_history(ctx)
            if history_res.is_err:
                return Result.err(history_res.unwrap_err())
            return Result.ok(frozenset(d for change in history_res.unwrap() for d in change.credits))

        return self._run(use_case)


@dataclass(frozen=True, slots=True)
class ClosedPeriod:
    payday: date
    account: str  # the account of the entry whose span holds the payday
    start: date  # the previous payday
    end: date  # the day before `payday`


class ClosedPeriods(UnitOfWork[list[ClosedPeriod], PaydayDatesError]):
    def execute(
        self, before: frozenset[date], *, calendars: Mapping[str, CalendarPlugin]
    ) -> Result[list[ClosedPeriod], PaydayDatesError]:
        """The periods closed by credits observed now and not in `before`, ascending."""

        def use_case(ctx: DbTransactionContext) -> Result[list[ClosedPeriod], PaydayDatesError]:
            history_res = observed_payday_history(ctx)
            if history_res.is_err:
                return Result.err(history_res.unwrap_err())
            history = history_res.unwrap()
            new = sorted({d for change in history for d in change.credits} - before)
            if not new:
                return Result.ok([])
            entries_res = list_calendar_entries_service(ctx)
            if entries_res.is_err:
                return Result.err(entries_res.unwrap_err())
            lookup_res = calendar_lookup(entries_res.unwrap(), calendars)
            if lookup_res.is_err and any(shifts(c.rule) for c in history):
                return Result.err(lookup_res.unwrap_err())
            calendar_on = lambda day: lookup_res.unwrap()(day)
            accounts_res = list_accounts_service(ctx)
            if accounts_res.is_err:
                return Result.err(accounts_res.unwrap_err())
            names = {a.id: a.name for a in accounts_res.unwrap()}
            closed: list[ClosedPeriod] = []
            for day in new:
                change = _span_of(history, day)[0]
                assert change.account_id is not None  # only an entry with an account has credits
                start = previous_payday(history, day, calendar_on).on
                closed.append(ClosedPeriod(day, names[change.account_id], start, day - timedelta(days=1)))
            return Result.ok(closed)

        return self._run(use_case)


class ListPaydays(UnitOfWork[list[PaydayEntry], PaydayError]):
    def execute(self) -> Result[list[PaydayEntry], PaydayError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[PaydayEntry], PaydayError]:
            return list_payday_entries_service(ctx)

        return self._run(use_case)
