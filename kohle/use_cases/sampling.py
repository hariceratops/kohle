"""The dates `kohle-cli report net-worth-history` samples: roles, the stored rule list, and
the sample dates it yields (design §7.2)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import Enum

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    EmptySamplingRules,
    InvalidRole,
    SalaryIsPayday,
    SamplingError,
    SamplingRulesError,
)
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.plugin.calendar_plugin import Calendar
from kohle.services.sampling_services import (
    current_rule_list_service,
    set_rule_list_service,
)
from kohle.use_cases.payday import PaydayChange, paydays
from kohle.use_cases.recurrence import (
    Recurrence,
    occurrences,
    parse_recurrence,
    render_recurrence,
)


class Role(Enum):
    mid_month = "mid-month"
    salary = "salary"


@dataclass(frozen=True, slots=True)
class SamplingRule:
    role: Role
    recurrence: Recurrence


@dataclass(frozen=True, slots=True)
class Sample:
    on: date
    roles: tuple[Role, ...]  # Role order; () only for the --to row that no rule reached


def parse_sampling_rules(text: str) -> Result[list[SamplingRule], SamplingRulesError]:
    rules: list[SamplingRule] = []
    for item in text.split(";"):
        if not item.strip():
            continue
        role_text, colon, rule_text = item.partition(":")
        if not colon:
            return Result.err(InvalidRole(item.strip(), None))
        try:
            role = Role(role_text.strip())
        except ValueError:
            return Result.err(InvalidRole(item.strip(), role_text.strip()))
        if role is Role.salary:
            return Result.err(SalaryIsPayday(item.strip()))
        recurrence = parse_recurrence(rule_text.strip())
        if recurrence.is_err:
            return Result.err(recurrence.unwrap_err())
        rules.append(SamplingRule(role, recurrence.unwrap()))
    if not rules:
        return Result.err(EmptySamplingRules())
    return Result.ok(rules)


def render_sampling_rules(rules: Sequence[SamplingRule]) -> str:
    return "; ".join(f"{r.role.value}: {render_recurrence(r.recurrence)}" for r in rules)


def sample_dates(
    rules: Sequence[SamplingRule],
    payday_history: Sequence[PaydayChange],
    calendar_on: Callable[[date], Calendar],
    start: date,
    end: date,
) -> list[Sample]:
    """Every date a rule lands on, and every payday, in [start, end], one Sample
    per date with every role that reached it, ascending; then `end` with no
    role unless it is already the last date. Paydays are the `salary` role; an
    empty history has none. No price access: a backfill can call this to learn
    which dates need closes."""
    roles_by_date: dict[date, set[Role]] = {}
    for rule in rules:
        for day in occurrences(rule.recurrence, start, end, calendar_on):
            roles_by_date.setdefault(day, set()).add(rule.role)
    for day in (p.on for p in paydays(payday_history, calendar_on, start, end)):
        roles_by_date.setdefault(day, set()).add(Role.salary)
    samples = [
        Sample(day, tuple(r for r in Role if r in roles_by_date[day])) for day in sorted(roles_by_date)
    ]
    if not samples or samples[-1].on != end:
        samples.append(Sample(end, ()))
    return samples


def current_sampling_rules(ctx: DbTransactionContext) -> Result[list[SamplingRule], SamplingRulesError]:
    stored = current_rule_list_service(ctx)
    if stored.is_err:
        return Result.err(stored.unwrap_err())
    return parse_sampling_rules(stored.unwrap().rules)


class SetSamplingRules(UnitOfWork[str, SamplingRulesError]):
    def execute(self, text: str) -> Result[str, SamplingRulesError]:
        parsed = parse_sampling_rules(text)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        canonical = render_sampling_rules(parsed.unwrap())

        def use_case(ctx: DbTransactionContext) -> Result[str, SamplingRulesError]:
            ctx.label = f"net-worth-sampling set {canonical}"
            written = set_rule_list_service(ctx, canonical)
            if written.is_err:
                return Result.err(written.unwrap_err())
            return Result.ok(canonical)

        return self._run(use_case)


class ListSamplingRules(UnitOfWork[str, SamplingError]):
    def execute(self) -> Result[str, SamplingError]:
        def use_case(ctx: DbTransactionContext) -> Result[str, SamplingError]:
            stored = current_rule_list_service(ctx)
            if stored.is_err:
                return Result.err(stored.unwrap_err())
            return Result.ok(stored.unwrap().rules)

        return self._run(use_case)
