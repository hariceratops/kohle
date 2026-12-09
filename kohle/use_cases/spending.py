"""Net spending per expense account over a range. Reads no prices, so the
price guard covers it like budgeting.py."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from kohle.core.result import Result
from kohle.domain.domain_errors import SpendingError
from kohle.domain.models import Account, AccountType, JournalLine
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.services.journal_services import account_lines_service
from kohle.use_cases.budgeting import BudgetAccounts, budget_accounts, net_spent
from kohle.use_cases.journal import UNCLASSIFIED_EXPENSE
from kohle.use_cases.lots import line_costs


@dataclass(frozen=True, slots=True)
class SpendingRow:
    account_id: int
    name: str
    parent_id: int | None  # the parent row, not the account's parent; None at the top level
    depth: int
    spent: Decimal
    share: Decimal | None  # of the positive rows at this level; None when spent < 0 or none is positive
    has_children: bool


@dataclass(frozen=True, slots=True)
class _Tree:
    roots: list[Account]
    children: dict[int, list[Account]]


def _tree(partition: BudgetAccounts) -> _Tree:
    by_id = {a.id: a for a in partition.accounts.values()}
    unclassified_root = partition.accounts.get(UNCLASSIFIED_EXPENSE)
    children: dict[int, list[Account]] = defaultdict(list)
    for account in by_id.values():
        if account.parent_id is not None and account.id not in partition.people and account is not unclassified_root:
            children[account.parent_id].append(account)

    def has_expense_ancestor(account: Account) -> bool:
        parent = by_id.get(account.parent_id) if account.parent_id is not None else None
        while parent is not None:
            if parent.type == AccountType.expense:
                return True
            parent = by_id.get(parent.parent_id) if parent.parent_id is not None else None
        return False

    roots = [unclassified_root] if unclassified_root is not None else []
    roots += [a for a in partition.cappable() if not has_expense_ancestor(a)]
    return _Tree(roots, children)


def _subtree_ids(account: Account, children: Mapping[int, Sequence[Account]]) -> list[int]:
    ids = [account.id]
    for child in children.get(account.id, ()):
        ids.extend(_subtree_ids(child, children))
    return ids


def spending_accounts(partition: BudgetAccounts) -> frozenset[int]:
    """Every account whose lines some row counts."""
    tree = _tree(partition)
    return frozenset(i for root in tree.roots for i in _subtree_ids(root, tree.children))


@dataclass(frozen=True, slots=True)
class _Node:
    account: Account
    spent: Decimal
    children: list["_Node"]


def spending_rows(
    partition: BudgetAccounts,
    lines: Sequence[JournalLine],
    start: date,
    end: date,
    costs: Mapping[int, Decimal],
) -> list[SpendingRow]:
    tree = _tree(partition)
    in_range = [line for line in lines if start <= line.entry.entry_date <= end]
    by_account: dict[int, list[JournalLine]] = defaultdict(list)
    for line in in_range:
        by_account[line.account_id].append(line)

    def node(account: Account) -> _Node | None:
        ids = _subtree_ids(account, tree.children)
        if not any(i in by_account for i in ids):
            return None
        own = [line for i in ids for line in by_account.get(i, ())]
        kids = [n for child in tree.children.get(account.id, ()) if (n := node(child)) is not None]
        return _Node(account, net_spent(own, start, end, costs), kids)

    def flatten(level: list[_Node], depth: int, parent_id: int | None) -> list[SpendingRow]:
        ordered = sorted(level, key=lambda n: (-n.spent, n.account.name))
        positive = sum((n.spent for n in ordered if n.spent > 0), Decimal(0))
        rows: list[SpendingRow] = []
        for n in ordered:
            share = n.spent / positive if n.spent >= 0 and positive > 0 else None
            rows.append(SpendingRow(n.account.id, n.account.name, parent_id, depth, n.spent, share, bool(n.children)))
            rows.extend(flatten(n.children, depth + 1, n.account.id))
        return rows

    return flatten([n for root in tree.roots if (n := node(root)) is not None], 0, None)


class QuerySpending(UnitOfWork[list[SpendingRow], SpendingError]):
    def execute(self, start: date, end: date) -> Result[list[SpendingRow], SpendingError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[SpendingRow], SpendingError]:
            accounts_res = budget_accounts(ctx)
            if accounts_res.is_err:
                return Result.err(accounts_res.unwrap_err())
            partition = accounts_res.unwrap()

            lines_res = account_lines_service(ctx, spending_accounts(partition))
            if lines_res.is_err:
                return Result.err(lines_res.unwrap_err())
            lines = lines_res.unwrap()

            costs_res = line_costs(ctx, lines)
            if costs_res.is_err:
                return Result.err(costs_res.unwrap_err())
            return Result.ok(spending_rows(partition, lines, start, end, costs_res.unwrap()))

        return self._run(use_case)
