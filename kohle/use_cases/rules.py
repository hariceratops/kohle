import hashlib
import tomllib
from bisect import bisect_left
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    AccountNotFoundError,
    ApplyRulesError,
    MalformedRuleFile,
    RuleError,
    RulesChanged,
    UnitNotFoundError,
)
from kohle.domain.models import (
    BASE_CURRENCY,
    Account,
    AccountType,
    Rule,
    RuleKind,
    UnitKind,
)
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.services.account_services import (
    account_has_children_service,
    get_account_by_name_service,
)
from kohle.services.journal_services import Counterparty
from kohle.services.rule_services import (
    add_rule_service,
    list_rules_service,
    remove_rule_service,
    update_rule_service,
)
from kohle.services.unit_services import get_unit_by_identifier_service
from kohle.use_cases.accounts import (
    PENDING_REMITTANCES,
    own_account,
    people_account_ids,
)
from kohle.use_cases.conditions import (
    Predicate,
    When,
    compile_when,
    parse_stored_when,
    parse_when,
    render_when_inline,
    render_when_lines,
    toml_string,
)

RULE_PRIORITY_STEP = 100


@dataclass(frozen=True, slots=True)
class StoredRule:
    """A live rule with its condition parsed. ORM rows do not cross the
    session, so everything a caller needs is copied out."""

    rule_id: int
    priority: int
    account_id: int
    account_name: str
    when: When
    note: str | None
    kind: RuleKind = RuleKind.category
    unit_id: int | None = None
    unit_identifier: str | None = None


def stored_rules(ctx: DbTransactionContext) -> Result[list[StoredRule], RuleError]:
    """Live rules in evaluation order, `list_rules_service`'s `(priority, id)`.

    A stored condition that fails to parse can only come from a hand edit; it
    fails loudly rather than being skipped, since skipping would quietly
    disable a rule."""

    def convert(rules: list[Rule]) -> Result[list[StoredRule], RuleError]:
        out = []
        for rule in rules:
            when = parse_stored_when(rule.condition)
            if when.is_err:
                return Result.err(RuleError(f"stored rule {rule.id}: {when.unwrap_err()}"))
            out.append(
                StoredRule(
                    rule.id,
                    rule.priority,
                    rule.account_id,
                    rule.account.name,
                    when.unwrap(),
                    rule.note,
                    rule.kind,
                    rule.unit_id,
                    rule.unit.identifier if rule.unit is not None else None,
                )
            )
        return Result.ok(out)

    return list_rules_service(ctx).and_then(convert)


_RULE_FILE_HEADER = """\
# kohle classification rules, in priority order: the first rule that matches
# a line wins. Keys under [rule.when] must all hold; any = [...] needs one of
# its tables to hold; not = {...} must not hold.
# Leave `base` as it is: `kohle-cli classification-rules load` uses it to refuse if the stored rules
# changed after this file was rendered.
"""


def action_key(kind: RuleKind) -> str:
    """The rule-file key that names the rule's account. `account` is a
    category, whatever the account's type: the kind is never inferred."""
    return kind.value if kind is not RuleKind.category else "account"


_ACTION_KEYS = {
    "account": RuleKind.category,
    "transfer": RuleKind.transfer,
    "remittance": RuleKind.remittance,
}


def _render_rule_body(rules: Sequence[StoredRule]) -> str:
    entries = []
    for rule in rules:
        lines = ["[[rule]]", f"{action_key(rule.kind)} = {toml_string(rule.account_name)}"]
        if rule.unit_identifier is not None:
            lines.append(f"unit = {toml_string(rule.unit_identifier)}")
        if rule.note:
            lines.append(f"note = {toml_string(rule.note)}")
        lines.append("[rule.when]")
        lines.extend(render_when_lines(rule.when))
        entries.append("\n".join(lines) + "\n")
    return "\n".join(entries)


def rule_set_base(rules: Sequence[StoredRule]) -> str:
    """Fingerprint of the body alone, so ids and priority values, which the
    file never shows, cannot change it."""
    return hashlib.sha256(_render_rule_body(rules).encode()).hexdigest()[:16]


def render_rule_file(rules: Sequence[StoredRule]) -> str:
    text = f'{_RULE_FILE_HEADER}base = "{rule_set_base(rules)}"\n'
    if rules:
        text += "\n" + _render_rule_body(rules)
    return text


@dataclass(frozen=True, slots=True)
class FileRule:
    position: int  # 1-based index among the [[rule]] entries
    account: str
    note: str | None
    when: When
    kind: RuleKind = RuleKind.category
    unit: str | None = None


@dataclass(frozen=True, slots=True)
class RuleFile:
    base: str | None
    rules: tuple[FileRule, ...]


def _parse_file_rule(position: int, raw: dict) -> Result[FileRule, MalformedRuleFile]:
    for key in raw:
        if key not in (*_ACTION_KEYS, "unit", "note", "when"):
            return Result.err(MalformedRuleFile(position, key, "is not a known key"))
    actions = [key for key in raw if key in _ACTION_KEYS]
    if not actions:
        return Result.err(MalformedRuleFile(position, "account", "is required"))
    if len(actions) > 1:
        return Result.err(MalformedRuleFile(position, actions[1], f"cannot be combined with {actions[0]}"))
    action = actions[0]
    account = raw[action]
    if not isinstance(account, str) or not account.strip():
        return Result.err(MalformedRuleFile(position, action, "must be a non-empty string"))
    unit = raw.get("unit")
    if _ACTION_KEYS[action] is RuleKind.remittance:
        if unit is None:
            return Result.err(MalformedRuleFile(position, "unit", "is required with remittance"))
        if not isinstance(unit, str) or not unit.strip():
            return Result.err(MalformedRuleFile(position, "unit", "must be a non-empty string"))
    elif unit is not None:
        return Result.err(MalformedRuleFile(position, "unit", "is only allowed with remittance"))
    note = raw.get("note")
    if note is not None and not isinstance(note, str):
        return Result.err(MalformedRuleFile(position, "note", "must be a string"))
    if "when" not in raw:
        return Result.err(MalformedRuleFile(position, "when", "is required"))
    return (
        parse_when(raw["when"])
        .map_err(lambda err: err.at(position))
        # Patterns and notes are taken verbatim: a quoted TOML string's spaces
        # are deliberate. An empty note means no note.
        .map(lambda when: FileRule(position, account, note or None, when, _ACTION_KEYS[action], unit))
    )


def parse_rule_file(text: str) -> Result[RuleFile, MalformedRuleFile]:
    try:
        # Decimal keeps amount bounds exact; a float would not.
        data = tomllib.loads(text, parse_float=Decimal)
    except tomllib.TOMLDecodeError as err:
        return Result.err(MalformedRuleFile(None, None, f"not valid TOML: {err}"))
    for key in data:
        if key not in ("base", "rule"):
            return Result.err(MalformedRuleFile(None, key, "is not a known key"))
    base = data.get("base")
    if base is not None and not isinstance(base, str):
        return Result.err(MalformedRuleFile(None, "base", "must be a string"))
    raw_rules = data.get("rule", [])
    if not isinstance(raw_rules, list) or not all(isinstance(raw, dict) for raw in raw_rules):
        return Result.err(MalformedRuleFile(None, "rule", "must be an array of tables"))

    rules: list[FileRule] = []
    # Account names are globally unique, so the name stands in for the id here.
    seen: dict[tuple[When, RuleKind, str, str | None], int] = {}
    for position, raw in enumerate(raw_rules, start=1):
        parsed = _parse_file_rule(position, raw)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        rule = parsed.unwrap()
        earlier = seen.setdefault((rule.when, rule.kind, rule.account, rule.unit), position)
        if earlier != position:
            return Result.err(
                MalformedRuleFile(position, None, f"has the same account and conditions as rule {earlier}")
            )
        rules.append(rule)
    return Result.ok(RuleFile(base, tuple(rules)))


@dataclass(frozen=True, slots=True)
class PlannedRule:
    rule: FileRule
    account_id: int
    kept: StoredRule | None  # None: added
    priority: int  # priority after the apply
    unit_id: int | None = None


@dataclass(frozen=True, slots=True)
class RulePlan:
    base: str  # fingerprint of the stored set planned against
    rules: tuple[PlannedRule, ...]  # file order
    retired: tuple[StoredRule, ...]  # evaluation order
    reordered: frozenset[int]  # ids of kept rules that moved

    @property
    def added(self) -> tuple[PlannedRule, ...]:
        return tuple(p for p in self.rules if p.kept is None)

    @property
    def renoted(self) -> tuple[PlannedRule, ...]:
        return tuple(p for p in self.rules if p.kept is not None and p.kept.note != p.rule.note)

    @property
    def unchanged(self) -> int:
        kept = [p.kept for p in self.rules if p.kept is not None]
        renoted = {p.kept.rule_id for p in self.renoted if p.kept is not None}
        return sum(1 for k in kept if k.rule_id not in self.reordered and k.rule_id not in renoted)

    @property
    def updates(self) -> tuple[PlannedRule, ...]:
        """Kept rules whose stored priority or note changes."""
        return tuple(
            p for p in self.rules
            if p.kept is not None and (p.kept.priority != p.priority or p.kept.note != p.rule.note)
        )

    @property
    def is_empty(self) -> bool:
        return not self.added and not self.retired and not self.updates


def _longest_increasing(values: Sequence[int]) -> set[int]:
    """Positions of one longest strictly increasing subsequence (patience
    sorting with predecessor links)."""
    tails: list[int] = []
    previous: list[int | None] = []
    for position, value in enumerate(values):
        slot = bisect_left(tails, value, key=lambda t: values[t])
        previous.append(tails[slot - 1] if slot else None)
        if slot == len(tails):
            tails.append(position)
        else:
            tails[slot] = position
    chain: set[int] = set()
    node = tails[-1] if tails else None
    while node is not None:
        chain.add(node)
        node = previous[node]
    return chain


def _fit_into_gaps(matches: Sequence[StoredRule | None]) -> list[int] | None:
    """Priorities that keep every kept rule's own, or None when an added run
    has no room. Rules in one run share a priority and are ordered by id,
    which holds because the apply inserts them in file order and new ids are
    larger than every existing id."""
    priorities = [0] * len(matches)
    previous: StoredRule | None = None
    i = 0
    while i < len(matches):
        kept = matches[i]
        if kept is not None:
            priorities[i] = kept.priority
            previous = kept
            i += 1
            continue
        j = i
        while j < len(matches) and matches[j] is None:
            j += 1
        following = matches[j] if j < len(matches) else None
        for offset in range(j - i):
            if previous is None and following is None:
                priorities[i + offset] = RULE_PRIORITY_STEP * (offset + 1)
            elif previous is None:
                assert following is not None
                priorities[i + offset] = following.priority - RULE_PRIORITY_STEP
            elif following is None:
                priorities[i + offset] = previous.priority + RULE_PRIORITY_STEP
            elif following.priority > previous.priority:
                priorities[i + offset] = (previous.priority + following.priority) // 2
            else:
                return None
        i = j
    return priorities


def _assign_priorities(matches: Sequence[StoredRule | None]) -> list[int]:
    kept_keys = [(m.priority, m.rule_id) for m in matches if m is not None]
    if all(a < b for a, b in pairwise(kept_keys)):
        fitted = _fit_into_gaps(matches)
        if fitted is not None:
            return fitted
    return [RULE_PRIORITY_STEP * (i + 1) for i in range(len(matches))]


def plan_rule_changes(
    stored: Sequence[StoredRule],
    file: RuleFile,
    account_ids: Mapping[str, int],
    base: str,
    unit_ids: Mapping[str, int] | None = None,
) -> RulePlan:
    """Pure. A file rule keeps a live rule's id when `(when, kind, account, unit)` match;
    the first unmatched live rule wins, which only matters for legacy
    duplicates."""
    unit_ids = unit_ids or {}

    def file_unit_id(file_rule: FileRule) -> int | None:
        return unit_ids[file_rule.unit] if file_rule.unit is not None else None

    pool: dict[tuple[When, RuleKind, int, int | None], deque[StoredRule]] = {}
    for rule in stored:
        pool.setdefault((rule.when, rule.kind, rule.account_id, rule.unit_id), deque()).append(rule)
    matches: list[StoredRule | None] = []
    for file_rule in file.rules:
        queue = pool.get((file_rule.when, file_rule.kind, account_ids[file_rule.account], file_unit_id(file_rule)))
        matches.append(queue.popleft() if queue else None)

    kept_ids = {m.rule_id for m in matches if m is not None}
    retired = tuple(r for r in stored if r.rule_id not in kept_ids)

    evaluation_index = {r.rule_id: i for i, r in enumerate(stored)}
    kept_in_file_order = [m for m in matches if m is not None]
    stay = _longest_increasing([evaluation_index[m.rule_id] for m in kept_in_file_order])
    reordered = frozenset(m.rule_id for i, m in enumerate(kept_in_file_order) if i not in stay)

    priorities = _assign_priorities(matches)
    planned = tuple(
        PlannedRule(file_rule, account_ids[file_rule.account], kept, priority, file_unit_id(file_rule))
        for file_rule, kept, priority in zip(file.rules, matches, priorities, strict=True)
    )
    return RulePlan(base, planned, retired, reordered)


def _plan(
    ctx: DbTransactionContext, rule_file: RuleFile, expected_base: str | None
) -> Result[RulePlan, ApplyRulesError]:
    stored = stored_rules(ctx)
    if stored.is_err:
        return Result.err(stored.unwrap_err())
    live = stored.unwrap()
    current = rule_set_base(live)
    # A file without a base is planned against the current set: that is the
    # only reading under which an empty file can retire everything.
    for claimed in (rule_file.base, expected_base):
        if claimed is not None and claimed != current:
            return Result.err(RulesChanged(claimed, current))

    account_ids: dict[str, int] = {}
    unit_ids: dict[str, int] = {}
    people_ids: set[int] | None = None
    for file_rule in rule_file.rules:
        key = action_key(file_rule.kind)
        found = get_account_by_name_service(ctx, file_rule.account)
        if found.is_err:
            err = found.unwrap_err()
            if isinstance(err, AccountNotFoundError):
                return Result.err(
                    MalformedRuleFile(file_rule.position, key, f"no account named '{file_rule.account}'")
                )
            return Result.err(err)
        account = found.unwrap()
        if file_rule.account not in account_ids:
            has_children = account_has_children_service(ctx, account.id)
            if has_children.is_err:
                return Result.err(has_children.unwrap_err())
            if has_children.unwrap():
                return Result.err(
                    MalformedRuleFile(
                        file_rule.position,
                        key,
                        f"'{file_rule.account}' has sub-accounts; a rule must send lines to a leaf account",
                    )
                )
            account_ids[file_rule.account] = account.id
        if file_rule.kind is not RuleKind.category:
            if people_ids is None:
                people_res = people_account_ids(ctx)
                if people_res.is_err:
                    return Result.err(people_res.unwrap_err())
                people_ids = people_res.unwrap()
            refusal = _transfer_counterpart_problem(account, people_ids)
            if refusal is not None:
                return Result.err(MalformedRuleFile(file_rule.position, key, refusal))
        if file_rule.unit is not None and file_rule.unit not in unit_ids:
            unit_res = get_unit_by_identifier_service(ctx, file_rule.unit)
            if unit_res.is_err:
                err = unit_res.unwrap_err()
                if isinstance(err, UnitNotFoundError):
                    return Result.err(
                        MalformedRuleFile(file_rule.position, "unit", f"no unit named '{file_rule.unit}'")
                    )
                return Result.err(err)
            unit = unit_res.unwrap()
            if unit.kind is not UnitKind.currency or unit.identifier == BASE_CURRENCY:
                return Result.err(
                    MalformedRuleFile(
                        file_rule.position, "unit", f"'{unit.identifier}' is not a currency other than {BASE_CURRENCY}"
                    )
                )
            unit_ids[file_rule.unit] = unit.id
    return Result.ok(plan_rule_changes(live, rule_file, account_ids, current, unit_ids))


def _transfer_counterpart_problem(account: Account, people_ids: set[int]) -> str | None:
    if account.name == PENDING_REMITTANCES:
        return f"'{account.name}' is kohle's pending bucket"
    if account.id in people_ids:
        return f"'{account.name}' is a People account; money to or from a person stays with `kohle-cli ledger-entries split`"
    if not own_account(account, people_ids):
        assert account.type in (AccountType.expense, AccountType.income)
        return (
            f"'{account.name}' is an {account.type.value} account; "
            "a transfer's counterpart must be an own asset or liability account"
        )
    return None


class PlanRuleFile(UnitOfWork[RulePlan, ApplyRulesError]):
    def execute(self, text: str) -> Result[RulePlan, ApplyRulesError]:
        parsed = parse_rule_file(text)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        rule_file = parsed.unwrap()
        return self._run(lambda ctx: _plan(ctx, rule_file, None))


class ApplyRuleFile(UnitOfWork[RulePlan, ApplyRulesError]):
    def execute(self, text: str, base: str) -> Result[RulePlan, ApplyRulesError]:
        parsed = parse_rule_file(text)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        rule_file = parsed.unwrap()

        def use_case(ctx: DbTransactionContext) -> Result[RulePlan, ApplyRulesError]:
            # Re-planned inside the writing transaction: the plan the user
            # confirmed was made in another one, and the base check here is
            # what refuses a change that landed in between.
            planned = _plan(ctx, rule_file, base)
            if planned.is_err or planned.unwrap().is_empty:
                return planned
            plan = planned.unwrap()
            ctx.label = (
                f"classification-rules load ({len(plan.added)} added, {len(plan.retired)} retired, {len(plan.updates)} changed)"
            )
            for rule in plan.retired:
                retired = remove_rule_service(ctx, rule.rule_id)
                if retired.is_err:
                    return Result.err(retired.unwrap_err())
            for item in plan.updates:
                assert item.kept is not None
                updated = update_rule_service(ctx, item.kept.rule_id, item.priority, item.rule.note)
                if updated.is_err:
                    return Result.err(updated.unwrap_err())
            for item in plan.added:
                added = add_rule_service(
                    ctx,
                    render_when_inline(item.rule.when),
                    item.account_id,
                    item.priority,
                    item.rule.note,
                    item.rule.kind,
                    item.unit_id,
                )
                if added.is_err:
                    return Result.err(added.unwrap_err())
            return planned

        return self._run(use_case)


@dataclass(frozen=True, slots=True)
class CompiledRule:
    """A rule with its conditions already compiled, carrying the two ids the
    classification record needs. The compilation has to happen once per import
    rather than once per row."""

    rule_id: int
    account_id: int
    holds: Predicate
    kind: RuleKind = RuleKind.category
    unit_id: int | None = None


def compile_rules(rules: Iterable[StoredRule]) -> list[CompiledRule]:
    """Compile a rule set in the order the caller supplies it.

    Order-dependent and must not sort: `list_rules_service`'s
    `(priority, id)` ordering is the evaluation contract, and `match_rule`
    takes the first hit (design §2.3).

    Returns a plain list rather than a Result: `stored_rules` has already
    validated every pattern, so compilation cannot fail.
    """
    return [
        CompiledRule(rule.rule_id, rule.account_id, compile_when(rule.when), rule.kind, rule.unit_id)
        for rule in rules
    ]


def match_rule(
    compiled: Sequence[CompiledRule],
    description: str,
    counterparty: Counterparty,
    amount: Decimal,
    statement_account_id: int | None = None,
) -> CompiledRule | None:
    """The first rule whose conditions hold.

    A transfer or remittance rule whose counterpart is `statement_account_id`
    is skipped: a move from an account to itself means nothing, and the same
    rule file has to serve every statement, so it cannot be refused when the
    file is applied.

    Pure and session-free: making this a unit of work would open a second
    transaction inside the import loop (design §5.2).
    """
    for rule in compiled:
        if rule.kind is not RuleKind.category and rule.account_id == statement_account_id:
            continue
        if rule.holds(description, counterparty, amount):
            return rule
    return None


class ShowRules(UnitOfWork[str, RuleError]):
    def execute(self) -> Result[str, RuleError]:
        def use_case(ctx: DbTransactionContext) -> Result[str, RuleError]:
            return stored_rules(ctx).map(render_rule_file)

        return self._run(use_case)
