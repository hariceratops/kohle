from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    AccountError,
    AccountNotFoundError,
    DuplicateIBAN,
    EmptyAccountName,
    EmptyIBAN,
    KohleAccountFixed,
    ParentAccountNotFound,
    ParentHasPostings,
    ParentInsideAccount,
    ParentIsBucket,
    ParentIsRuleTarget,
    PostingOnParent,
    ReservedAccountName,
    RuleOnParent,
)
from kohle.domain.models import Account, AccountType
from kohle.domain.row_ref import RowRef
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.services.account_services import (
    account_by_id_service,
    account_has_postings_service,
    add_account_service,
    descendant_account_ids_service,
    get_account_by_name_service,
    list_accounts_service,
    list_child_accounts_service,
    posted_entry_ids_service,
    rename_account_service,
    set_account_iban_service,
)
from kohle.services.journal_services import entry_account_ids_service
from kohle.services.rule_services import list_rules_service
from kohle.use_cases.conditions import normalise_iban
from kohle.use_cases.edits import Edited

PEOPLE_ROOT = "People"
UNCLASSIFIED_EXPENSE = "Unclassified Expense"
UNCLASSIFIED_INCOME = "Unclassified Income"
PENDING_REMITTANCES = "Pending Remittances"
BUCKET_NAMES = (UNCLASSIFIED_EXPENSE, UNCLASSIFIED_INCOME, PENDING_REMITTANCES)
# The four accounts kohle looks up by name. Not "own accounts": own_account()
# already means the user's balance-sheet accounts outside People.
KOHLE_ACCOUNT_NAMES = (PEOPLE_ROOT, *BUCKET_NAMES)


class AddAccount(UnitOfWork[Account, AccountError]):
    def execute(
        self,
        account_name: str,
        account_type: AccountType,
        iban: str | None = None,
        parent_name: str | None = None,
    ) -> Result[Account, AccountError]:
        def use_case(ctx: DbTransactionContext) -> Result[Account, AccountError]:
            name = account_name.strip()
            if not name:
                return Result.err(EmptyAccountName())

            parent_id = None
            if parent_name:
                parent_res = get_account_by_name_service(ctx, parent_name)
                if parent_res.is_err:
                    return Result.err(ParentAccountNotFound(parent_name))
                parent_id = parent_res.unwrap().id
                has_postings = account_has_postings_service(ctx, parent_id)
                if has_postings.is_err:
                    return Result.err(has_postings.unwrap_err())
                if has_postings.unwrap():
                    return Result.err(ParentHasPostings(parent_name))

            if iban:
                accounts_res = list_accounts_service(ctx)
                if accounts_res.is_err:
                    return Result.err(accounts_res.unwrap_err())
                clash = iban_break(iban, None, accounts_res.unwrap())
                if clash is not None:
                    return Result.err(clash.error)

            ctx.label = f"add-account {name}"
            return add_account_service(ctx, name, account_type, iban or None, parent_id)

        return self._run(use_case)


class FindAccountId(UnitOfWork[int, AccountError]):
    def execute(self, name: str) -> Result[int, AccountError]:
        def use_case(ctx: DbTransactionContext) -> Result[int, AccountError]:
            return get_account_by_name_service(ctx, name).map(lambda account: account.id)

        return self._run(use_case)


class RenameAccount(UnitOfWork[Edited[str], AccountError]):
    def execute(self, account_id: int, name: str) -> Result[Edited[str], AccountError]:
        def use_case(ctx: DbTransactionContext) -> Result[Edited[str], AccountError]:
            found = account_by_id_service(ctx, account_id)
            if found.is_err:
                return Result.err(found.unwrap_err())
            old = found.unwrap().name
            new = name.strip()
            if new == old:
                return Result.ok(Edited(old, old))
            if not new:
                return Result.err(EmptyAccountName())
            if old in KOHLE_ACCOUNT_NAMES:
                return Result.err(KohleAccountFixed(old, "renamed"))
            if new in KOHLE_ACCOUNT_NAMES:
                return Result.err(ReservedAccountName(new))

            ctx.label = f"rename-account {old} → {new}"
            return rename_account_service(ctx, account_id, new).map(lambda _: Edited(old, new))

        return self._run(use_case)


class SetAccountIban(UnitOfWork[Edited[str | None], AccountError]):
    def execute(self, account_id: int, iban: str | None) -> Result[Edited[str | None], AccountError]:
        """`None` clears the IBAN; an empty string is refused, not read as `None`."""

        def use_case(ctx: DbTransactionContext) -> Result[Edited[str | None], AccountError]:
            found = account_by_id_service(ctx, account_id)
            if found.is_err:
                return Result.err(found.unwrap_err())
            account = found.unwrap()
            old = account.iban
            if iban == old:
                return Result.ok(Edited(old, old))
            if iban is not None:
                if not normalise_iban(iban):
                    return Result.err(EmptyIBAN())
                accounts_res = list_accounts_service(ctx)
                if accounts_res.is_err:
                    return Result.err(accounts_res.unwrap_err())
                clash = iban_break(iban, account_id, accounts_res.unwrap())
                if clash is not None:
                    return Result.err(clash.error)

            before = "-" if old is None else old
            after = "-" if iban is None else iban
            ctx.label = f"set-account-iban {account.name}: {before} → {after}"
            return set_account_iban_service(ctx, account_id, iban).map(lambda _: Edited(old, iban))

        return self._run(use_case)


class ListAccount(UnitOfWork[list[Account], AccountError]):
    def execute(self) -> Result[list[Account], AccountError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[Account], AccountError]:
            return list_accounts_service(ctx)

        return self._run(use_case)


class ListChildAccounts(UnitOfWork[list[Account], AccountError]):
    def execute(self, parent_name: str) -> Result[list[Account], AccountError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[Account], AccountError]:
            return (
                get_account_by_name_service(ctx, parent_name)
                .and_then(lambda parent: list_child_accounts_service(ctx, parent.id))
            )

        return self._run(use_case)


def own_account(account: Account, people_ids: set[int]) -> bool:
    """Asset or liability, outside the People subtree: the one definition of
    "own account", shared by net worth and transfer rules."""
    return account.type in (AccountType.asset, AccountType.liability) and account.id not in people_ids


def people_account_ids(ctx: DbTransactionContext) -> Result[set[int], AccountError]:
    """The People subtree's ids; empty when the root does not exist yet, so a
    ledger that never used People is not an error for callers that only need to
    exclude it."""
    people_res = get_account_by_name_service(ctx, PEOPLE_ROOT)
    if people_res.is_err:
        err = people_res.unwrap_err()
        return Result.ok(set()) if isinstance(err, AccountNotFoundError) else Result.err(err)
    return descendant_account_ids_service(ctx, people_res.unwrap().id).map(set)


@dataclass(frozen=True, slots=True)
class BalanceSheetAccounts:
    own: dict[int, str]
    people: dict[int, str]


def balance_sheet_accounts(ctx: DbTransactionContext) -> Result[BalanceSheetAccounts, AccountError]:
    """The net-worth partition, account id to name: asset and liability
    accounts outside the People subtree (`own`), and the People subtree of any
    type (`people`). Shared so "own account" has one definition."""
    people_res = get_account_by_name_service(ctx, PEOPLE_ROOT)
    if people_res.is_err:
        return Result.err(people_res.unwrap_err())

    people_ids_res = descendant_account_ids_service(ctx, people_res.unwrap().id)
    if people_ids_res.is_err:
        return Result.err(people_ids_res.unwrap_err())
    people_ids = set(people_ids_res.unwrap())

    accounts_res = list_accounts_service(ctx)
    if accounts_res.is_err:
        return Result.err(accounts_res.unwrap_err())
    accounts = accounts_res.unwrap()
    return Result.ok(BalanceSheetAccounts(
        own={a.id: a.name for a in accounts if own_account(a, people_ids)},
        people={a.id: a.name for a in accounts if a.id in people_ids},
    ))


def get_or_create_account(ctx: DbTransactionContext, name: str, account_type: AccountType):
    existing = get_account_by_name_service(ctx, name)
    if existing.is_ok or not isinstance(existing.unwrap_err(), AccountNotFoundError):
        return existing
    return add_account_service(ctx, name, account_type)


@dataclass(frozen=True, slots=True)
class TreeBreak:
    """A tree or IBAN rule a change would break. `error` is what a command
    refuses with. `rows` are the live rows on the other side of the rule, and
    `column` is the column that put each one there (None: its creation). Undo
    names the groups that wrote them."""

    error: AccountError
    rows: tuple[RowRef, ...] = ()
    column: str | None = None


# These rules read the ledger as it stands, flushed change or not, so that a
# command can ask before writing and undo after.


def parent_break(ctx: DbTransactionContext, parent: Account) -> Result[TreeBreak | None, AccountError]:
    """Whether `parent` is an account that must not have a child."""
    posted_res = posted_entry_ids_service(ctx, parent.id)
    if posted_res.is_err:
        return Result.err(posted_res.unwrap_err())
    if posted_res.unwrap():
        entries = tuple(RowRef("journal_entries", entry_id) for entry_id in posted_res.unwrap())
        return Result.ok(TreeBreak(ParentHasPostings(parent.name), entries))

    rules_res = list_rules_service(ctx)
    if rules_res.is_err:
        return Result.err(AccountError(str(rules_res.unwrap_err())))
    targeting = tuple(RowRef("rules", rule.id) for rule in rules_res.unwrap() if rule.account_id == parent.id)
    if targeting:
        return Result.ok(TreeBreak(ParentIsRuleTarget(parent.name), targeting))

    if parent.name in BUCKET_NAMES:
        return Result.ok(TreeBreak(ParentIsBucket(parent.name)))
    return Result.ok(None)


def ancestors(parents: Mapping[int, int | None], start: int) -> list[int]:
    """`start`, its parent and so on up. Stops at an id already seen, so that a
    damaged tree cannot hang the walk."""
    chain: list[int] = []
    current: int | None = start
    while current is not None and current not in chain:
        chain.append(current)
        current = parents.get(current)
    return chain


def cycle_break(child: Account, parent: Account, parents: Mapping[int, int | None]) -> TreeBreak | None:
    chain = ancestors(parents, parent.id)
    if child.id not in chain:
        return None
    between = tuple(RowRef("accounts", account_id) for account_id in chain[: chain.index(child.id)])
    return TreeBreak(ParentInsideAccount(child.name, parent.name), between, "parent_id")


def iban_break(iban: str, account_id: int | None, accounts: Iterable[Account]) -> TreeBreak | None:
    wanted = normalise_iban(iban)
    for other in accounts:
        if other.id != account_id and other.iban is not None and normalise_iban(other.iban) == wanted:
            return TreeBreak(
                DuplicateIBAN(iban, other.iban, other.name), (RowRef("accounts", other.id),), "iban"
            )
    return None


def revert_tree_break(
    ctx: DbTransactionContext, restored: Collection[RowRef], updated: Mapping[RowRef, Collection[str]]
) -> Result[TreeBreak | None, AccountError]:
    """The first rule a revert leaves broken, looking only at the rows it
    brought back or re-pointed and what those touch, so that a break elsewhere
    in the ledger blocks nothing. Asked after the revert has written.
    """
    restored_ids = {row.row_id for row in restored if row.table == "accounts"}
    iban_ids = {row.row_id for row, columns in updated.items() if row.table == "accounts" and "iban" in columns}
    account_ids = sorted(restored_ids | iban_ids)
    entry_ids = sorted(row.row_id for row in restored if row.table == "journal_entries")
    rule_ids = {row.row_id for row in restored if row.table == "rules"}
    if not (account_ids or entry_ids or rule_ids):
        return Result.ok(None)

    accounts_res = list_accounts_service(ctx)
    if accounts_res.is_err:
        return Result.err(accounts_res.unwrap_err())
    accounts = accounts_res.unwrap()
    by_id = {account.id: account for account in accounts}
    parents = {account.id: account.parent_id for account in accounts}
    children: dict[int, list[RowRef]] = {}
    for account in accounts:
        if account.parent_id is not None:
            children.setdefault(account.parent_id, []).append(RowRef("accounts", account.id))

    for account_id in account_ids:
        account = by_id[account_id]
        if account_id in restored_ids and account.parent_id is not None:
            parent = by_id[account.parent_id]
            looped = cycle_break(account, parent, parents)
            if looped is not None:
                return Result.ok(looped)
            parent_res = parent_break(ctx, parent)
            if parent_res.is_err or parent_res.unwrap() is not None:
                return parent_res
        if account.iban is not None:
            clash = iban_break(account.iban, account.id, accounts)
            if clash is not None:
                return Result.ok(clash)

    if entry_ids:
        posted_res = entry_account_ids_service(ctx, entry_ids)
        if posted_res.is_err:
            return Result.err(AccountError(str(posted_res.unwrap_err())))
        for account_id in sorted(posted_res.unwrap()):
            if account_id in children:
                on_parent = PostingOnParent(by_id[account_id].name)
                return Result.ok(TreeBreak(on_parent, tuple(children[account_id]), "parent_id"))

    if rule_ids:
        rules_res = list_rules_service(ctx)
        if rules_res.is_err:
            return Result.err(AccountError(str(rules_res.unwrap_err())))
        for rule in sorted(rules_res.unwrap(), key=lambda r: r.id):
            if rule.id in rule_ids and rule.account_id in children:
                targeted = RuleOnParent(by_id[rule.account_id].name)
                return Result.ok(TreeBreak(targeted, tuple(children[rule.account_id]), "parent_id"))

    return Result.ok(None)
