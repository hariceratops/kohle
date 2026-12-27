"""Spending caps: the account partition and the cap use cases (design §5, §8).
Reads no prices, so the price guard covers it like journal.py."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from types import MappingProxyType

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    AccountError,
    AccountNotFoundError,
    BudgetError,
    CapError,
    CapWriteError,
    InvalidCapAmount,
    InvalidRecurrence,
    NoCapInForce,
    UncappableAccount,
)
from kohle.domain.models import Account, AccountType, CapEntry, JournalLine
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.plugin.calendar_plugin import Calendar, CalendarPlugin
from kohle.services.account_services import (
    descendant_account_ids_service,
    get_account_by_name_service,
    list_accounts_service,
)
from kohle.services.calendar_services import list_calendar_entries_service
from kohle.services.cap_services import list_cap_entries_service, put_cap_entry_service
from kohle.services.journal_services import account_lines_service
from kohle.use_cases.accounts import PEOPLE_ROOT
from kohle.use_cases.journal import UNCLASSIFIED_EXPENSE
from kohle.use_cases.lots import line_costs
from kohle.use_cases.payday import (
    Boundary,
    PaydayChange,
    PaydayRule,
    observed_payday_history,
    payday_boundary,
)
from kohle.use_cases.recurrence import (
    KINDS,
    Recurrence,
    next_occurrence,
    parse_recurrence,
    render_recurrence,
    shifts,
)
from kohle.use_cases.workday_calendar import calendar_lookup

CapRule = Recurrence | PaydayRule

_NO_COSTS: Mapping[int, Decimal] = MappingProxyType({})


def parse_cap_rule(text: str) -> Result[CapRule, InvalidRecurrence]:
    if text.split() == ["payday"]:
        return Result.ok(PaydayRule())
    parsed = parse_recurrence(text, kinds=(*KINDS, "payday"))
    if parsed.is_err:
        return Result.err(parsed.unwrap_err())
    return Result.ok(parsed.unwrap())


def render_cap_rule(rule: CapRule) -> str:
    return "payday" if isinstance(rule, PaydayRule) else render_recurrence(rule)


@dataclass(frozen=True, slots=True)
class BudgetAccounts:
    accounts: dict[str, Account]
    people: frozenset[int]
    unclassified: frozenset[int]  # empty before the first import creates the account

    def cappable(self) -> list[Account]:
        """Expense accounts outside both subtrees, by name: what `kohle-cli spending-cap set`
        accepts, and the accounts whose lines the uncapped row counts."""
        return [
            a for _, a in sorted(self.accounts.items())
            if a.type == AccountType.expense and a.id not in self.people and a.id not in self.unclassified
        ]


def _subtree(ctx: DbTransactionContext, root: str) -> Result[frozenset[int], AccountError]:
    root_res = get_account_by_name_service(ctx, root)
    if root_res.is_err:
        return Result.err(root_res.unwrap_err())
    ids_res = descendant_account_ids_service(ctx, root_res.unwrap().id)
    if ids_res.is_err:
        return Result.err(ids_res.unwrap_err())
    return Result.ok(frozenset(ids_res.unwrap()))


def budget_accounts(ctx: DbTransactionContext) -> Result[BudgetAccounts, AccountError]:
    accounts_res = list_accounts_service(ctx)
    if accounts_res.is_err:
        return Result.err(accounts_res.unwrap_err())

    people_res = _subtree(ctx, PEOPLE_ROOT)
    if people_res.is_err:
        return Result.err(people_res.unwrap_err())

    unclassified_res = _subtree(ctx, UNCLASSIFIED_EXPENSE)
    if unclassified_res.is_err:
        if not isinstance(unclassified_res.unwrap_err(), AccountNotFoundError):
            return Result.err(unclassified_res.unwrap_err())
        unclassified: frozenset[int] = frozenset()
    else:
        unclassified = unclassified_res.unwrap()

    return Result.ok(BudgetAccounts(
        accounts={a.name: a for a in accounts_res.unwrap()},
        people=people_res.unwrap(),
        unclassified=unclassified,
    ))


def check_cappable(accounts: BudgetAccounts, name: str) -> Result[Account, UncappableAccount]:
    """Checks in this order so each message names the real problem: person
    accounts are usually of type expense, and Unclassified Expense always is."""
    def refuse(problem: str) -> Result[Account, UncappableAccount]:
        return Result.err(UncappableAccount(name, problem, [a.name for a in accounts.cappable()]))

    account = accounts.accounts.get(name)
    if account is None:
        return refuse("no such account")
    if account.id in accounts.unclassified:
        return refuse("it has its own row in budget")
    if account.id in accounts.people:
        return refuse("it is a person under People")
    if account.type != AccountType.expense:
        return refuse(f"it is an {account.type.value} account")
    return Result.ok(account)


class SetCap(UnitOfWork[CapEntry, CapWriteError]):
    def execute(
        self, account_name: str, amount: Decimal, rule: str, effective_from: date
    ) -> Result[CapEntry, CapWriteError]:
        if not amount.is_finite() or amount < 0:
            return Result.err(InvalidCapAmount(amount))
        parsed = parse_cap_rule(rule)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        canonical = render_cap_rule(parsed.unwrap())

        def use_case(ctx: DbTransactionContext) -> Result[CapEntry, CapWriteError]:
            accounts_res = budget_accounts(ctx)
            if accounts_res.is_err:
                return Result.err(accounts_res.unwrap_err())
            account_res = check_cappable(accounts_res.unwrap(), account_name)
            if account_res.is_err:
                return Result.err(account_res.unwrap_err())
            ctx.label = f"spending-cap set {account_name} {amount.normalize():f} from {effective_from.isoformat()}"
            put_res = put_cap_entry_service(ctx, account_res.unwrap().id, effective_from, amount, canonical)
            if put_res.is_err:
                return Result.err(put_res.unwrap_err())
            return Result.ok(put_res.unwrap())

        return self._run(use_case)


class EndCap(UnitOfWork[CapEntry, CapWriteError]):
    def execute(self, account_name: str, effective_from: date) -> Result[CapEntry, CapWriteError]:
        def use_case(ctx: DbTransactionContext) -> Result[CapEntry, CapWriteError]:
            accounts_res = budget_accounts(ctx)
            if accounts_res.is_err:
                return Result.err(accounts_res.unwrap_err())
            account_res = check_cappable(accounts_res.unwrap(), account_name)
            if account_res.is_err:
                return Result.err(account_res.unwrap_err())
            account = account_res.unwrap()

            entries_res = list_cap_entries_service(ctx)
            if entries_res.is_err:
                return Result.err(entries_res.unwrap_err())
            latest = next(
                (
                    e for e in reversed(entries_res.unwrap())
                    if e.account_id == account.id and e.effective_from <= effective_from
                ),
                None,
            )
            # An end entry at D itself is a replay; an earlier one leaves nothing to end.
            if latest is None or (latest.amount is None and latest.effective_from < effective_from):
                return Result.err(NoCapInForce(account_name, effective_from))
            ctx.label = f"spending-cap end {account_name} from {effective_from.isoformat()}"
            put_res = put_cap_entry_service(ctx, account.id, effective_from, None, None)
            if put_res.is_err:
                return Result.err(put_res.unwrap_err())
            return Result.ok(put_res.unwrap())

        return self._run(use_case)


class ListCaps(UnitOfWork[list[CapEntry], CapError]):
    def execute(self) -> Result[list[CapEntry], CapError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[CapEntry], CapError]:
            return list_cap_entries_service(ctx)

        return self._run(use_case)


@dataclass(frozen=True, slots=True)
class Cap:
    amount: Decimal
    rule: CapRule


@dataclass(frozen=True, slots=True)
class CapChange:
    """One entry of an account's cap history, with its rule parsed. `cap` None
    is an end entry: no cap from `effective_from`."""

    effective_from: date
    cap: Cap | None


@dataclass(frozen=True, slots=True)
class Period:
    start: date
    end: date
    cap: Decimal
    short: bool
    overdue_since: date | None = None

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


def cap_periods(
    history: Sequence[CapChange],
    paydays: Sequence[PaydayChange],
    calendar_on: Callable[[date], Calendar],
    through: date,
    *,
    today: date,
) -> list[Period]:
    """One account's periods that start on or before `through`, oldest first.
    An entry cuts the running period on the day before it, unless it repeats
    the entry before it. `today` decides whether a payday cap's running period
    is overdue; it cannot be derived from `through`, which stops at the range end."""
    entries = [c for i, c in enumerate(history) if i == 0 or c.cap != history[i - 1].cap]
    periods: list[Period] = []
    for i, entry in enumerate(entries):
        if entry.cap is None:
            continue
        span_end = entries[i + 1].effective_from - timedelta(days=1) if i + 1 < len(entries) else None
        rule = entry.cap.rule

        def next_boundary(after: date, rule: CapRule = rule) -> Boundary:
            if isinstance(rule, PaydayRule):
                return payday_boundary(paydays, after, today, calendar_on)
            return Boundary(next_occurrence(rule, after, calendar_on), None)

        start = entry.effective_from
        while start <= through and (span_end is None or start <= span_end):
            boundary = next_boundary(start)
            natural_end = boundary.next_start - timedelta(days=1)
            end = natural_end if span_end is None else min(natural_end, span_end)
            starts_on_occurrence = next_boundary(start - timedelta(days=1)).next_start == start
            periods.append(
                Period(
                    start,
                    end,
                    entry.cap.amount,
                    short=not starts_on_occurrence or end != natural_end,
                    overdue_since=boundary.overdue_since if end == natural_end else None,
                )
            )
            start = end + timedelta(days=1)
    return periods


def net_spent(lines: Iterable[JournalLine], first: date, last: date, costs: Mapping[int, Decimal] = _NO_COSTS) -> Decimal:
    """Debits minus credits for lines dated in [first, last], each at its lot
    cost when it has one and at its recorded value otherwise."""
    return sum(
        (
            costs.get(line.id, line.value) * (1 if line.is_debit else -1)
            for line in lines
            if first <= line.entry.entry_date <= last
        ),
        Decimal(0),
    )


@dataclass(frozen=True, slots=True)
class CappedAccount:
    name: str
    history: list[CapChange]
    covers: frozenset[int]


@dataclass(frozen=True, slots=True)
class BudgetRow:
    account: str
    period: Period
    spent: Decimal
    day: int | None

    @property
    def over(self) -> Decimal:
        return self.spent - self.period.cap

    @property
    def is_over(self) -> bool:
        return self.spent > self.period.cap


@dataclass(frozen=True, slots=True)
class BudgetReport:
    rows: list[BudgetRow]
    unclassified: Decimal
    uncapped: Decimal


def in_force(history: Sequence[CapChange], day: date) -> Cap | None:
    """The cap in force on `day`; None before the first entry or under an end entry."""
    return next((c.cap for c in reversed(history) if c.effective_from <= day), None)


def uncapped_spent(
    capped: Sequence[CappedAccount],
    cappable: AbstractSet[int],
    lines: Sequence[JournalLine],
    start: date,
    end: date,
    costs: Mapping[int, Decimal] = _NO_COSTS,
) -> Decimal:
    """Net spending on cappable accounts in [start, end] by lines that no cap
    covered on their own date, on the account or any ancestor."""
    return net_spent(
        (
            line for line in lines
            if line.account_id in cappable
            and not any(
                line.account_id in c.covers and in_force(c.history, line.entry.entry_date) is not None
                for c in capped
            )
        ),
        start,
        end,
        costs,
    )


def period_rows(
    capped: Sequence[CappedAccount],
    lines: Sequence[JournalLine],
    paydays: Sequence[PaydayChange],
    calendar_on: Callable[[date], Calendar],
    start: date,
    end: date,
    today: date,
    costs: Mapping[int, Decimal] = _NO_COSTS,
) -> list[BudgetRow]:
    rows: list[BudgetRow] = []
    for account in capped:
        own = [line for line in lines if line.account_id in account.covers]
        for period in cap_periods(account.history, paydays, calendar_on, min(end, today), today=today):
            if period.end < start:
                continue
            day = (today - period.start).days + 1 if period.start <= today <= period.end else None
            rows.append(BudgetRow(account.name, period, net_spent(own, period.start, period.end, costs), day))
    return rows


class QueryBudget(UnitOfWork[BudgetReport, BudgetError]):
    def execute(
        self, start: date, end: date, today: date, *, calendars: Mapping[str, CalendarPlugin]
    ) -> Result[BudgetReport, BudgetError]:
        def use_case(ctx: DbTransactionContext) -> Result[BudgetReport, BudgetError]:
            accounts_res = budget_accounts(ctx)
            if accounts_res.is_err:
                return Result.err(accounts_res.unwrap_err())
            partition = accounts_res.unwrap()
            by_id = {a.id: a.name for a in partition.accounts.values()}

            entries_res = list_cap_entries_service(ctx)
            if entries_res.is_err:
                return Result.err(entries_res.unwrap_err())
            histories: dict[int, list[CapChange]] = defaultdict(list)
            for entry in entries_res.unwrap():
                if entry.amount is None or entry.rule is None:
                    histories[entry.account_id].append(CapChange(entry.effective_from, None))
                    continue
                parsed = parse_cap_rule(entry.rule)
                if parsed.is_err:
                    return Result.err(parsed.unwrap_err())
                histories[entry.account_id].append(
                    CapChange(entry.effective_from, Cap(entry.amount, parsed.unwrap()))
                )

            capped: list[CappedAccount] = []
            for account_id in sorted(histories, key=lambda i: by_id[i]):
                ids_res = descendant_account_ids_service(ctx, account_id)
                if ids_res.is_err:
                    return Result.err(ids_res.unwrap_err())
                capped.append(CappedAccount(by_id[account_id], histories[account_id], frozenset(ids_res.unwrap()) - partition.unclassified))

            payday_cap = any(
                isinstance(c.cap.rule, PaydayRule) for h in histories.values() for c in h if c.cap is not None
            )
            paydays: list[PaydayChange] = []
            if payday_cap:
                history_res = observed_payday_history(ctx)
                if history_res.is_err:
                    return Result.err(history_res.unwrap_err())
                paydays = history_res.unwrap()

            entries_res = list_calendar_entries_service(ctx)
            if entries_res.is_err:
                return Result.err(entries_res.unwrap_err())
            lookup_res = calendar_lookup(entries_res.unwrap(), calendars)
            evaluated = [
                c.cap.rule for h in histories.values() for c in h
                if c.cap is not None and not isinstance(c.cap.rule, PaydayRule)
            ] + [p.rule for p in paydays]
            if lookup_res.is_err and any(shifts(r) for r in evaluated):
                return Result.err(lookup_res.unwrap_err())
            # Only a shifting kind calls calendar_on, and with no start entry the refusal above ruled those out.
            calendar_on = lambda day: lookup_res.unwrap()(day)

            cappable = {a.id for a in partition.cappable()}
            wanted = set().union(*(c.covers for c in capped)) | cappable | partition.unclassified
            lines_res = account_lines_service(ctx, wanted)
            if lines_res.is_err:
                return Result.err(lines_res.unwrap_err())

            lines = lines_res.unwrap()
            costs_res = line_costs(ctx, lines)
            if costs_res.is_err:
                return Result.err(costs_res.unwrap_err())
            costs = costs_res.unwrap()
            rows = period_rows(capped, lines, paydays, calendar_on, start, end, today, costs)
            unclassified = net_spent((l for l in lines if l.account_id in partition.unclassified), start, end, costs)
            return Result.ok(BudgetReport(rows, unclassified, uncapped_spent(capped, cappable, lines, start, end, costs)))

        return self._run(use_case)
