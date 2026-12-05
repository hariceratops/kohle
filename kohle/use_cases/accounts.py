from dataclasses import dataclass

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    AccountError,
    AccountNotFoundError,
    EmptyAccountName,
    KohleAccountFixed,
    ParentAccountNotFound,
    ParentHasPostings,
    ReservedAccountName,
)
from kohle.domain.models import Account, AccountType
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
    rename_account_service,
)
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
