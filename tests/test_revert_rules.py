"""Undo and redo keep the tree and IBAN rules: refusal (e).

Issue 150. Design `dev/design/edit-and-update.md` §8, §9 and §13.1.
"""

from pathlib import Path

import pytest
from click.testing import CliRunner
from click.testing import Result as CliResult
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from kohle.app.cli.cli import cli
from kohle.db.connection import base
from kohle.domain.domain_errors import (
    Blocker,
    BlockReason,
    DuplicateIBAN,
    ParentInsideAccount,
    UndoBlocked,
)
from kohle.domain.models import Account, AccountType, OperationGroup
from kohle.domain.row_ref import RowRef
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import DbTransaction
from kohle.services.account_services import add_account_service
from kohle.use_cases.accounts import (
    PEOPLE_ROOT,
    UNCLASSIFIED_EXPENSE,
    FindAccountId,
    ancestors,
    cycle_break,
    iban_break,
)
from kohle.use_cases.operations import Redo, Undo

_SPACED = "DE89 3704 0044 0532 0130 00"
_PACKED = "DE89370400440532013000"


def _kohle(session_factory: sessionmaker, *args: str) -> CliResult:
    return CliRunner().invoke(cli, list(args), obj=session_factory)


def _ok(session_factory: sessionmaker, *args: str) -> str:
    result = _kohle(session_factory, *args)
    assert result.exit_code == 0, result.output
    return result.output


def _snapshot(session_factory: sessionmaker) -> dict[str, list[tuple]]:
    with session_factory() as session:
        return {
            table.name: [tuple(row) for row in session.execute(select(table).order_by(table.c.id))]
            for table in base.metadata.sorted_tables
        }


def _refused(session_factory: sessionmaker, *args: str) -> str:
    before = _snapshot(session_factory)
    result = _kohle(session_factory, *args)
    assert result.exit_code == 1, result.output
    assert _snapshot(session_factory) == before
    return result.output


def _newest_group(session_factory: sessionmaker) -> int:
    with session_factory() as session:
        return max(session.scalars(select(OperationGroup.id)))


def _account_id(session_factory: sessionmaker, name: str) -> int:
    return FindAccountId(session_factory()).execute(name).unwrap()


def _record(session_factory: sessionmaker, to: str, description: str = "Corner shop") -> None:
    _ok(session_factory, "record", "2026-03-05", description, "80", "--from", "Checking", "--to", to)


def _apply_rules(session_factory: sessionmaker, tmp_path: Path, account: str | None) -> None:
    """Replace the rules with one sending to `account`, or with none."""
    path = tmp_path / "rules.toml"
    path.write_text(f'[[rule]]\naccount = "{account}"\n[rule.when]\nany_field = "REWE"\n' if account else "")
    _ok(session_factory, "classification-rules", "load", str(path), "--yes")


@pytest.fixture
def ledger(session_factory: sessionmaker) -> sessionmaker:
    """Group 1 adds Checking, group 2 Groceries."""
    # The migration seeds People without a group, and the lot replay needs it.
    with session_factory() as session:
        session.add(Account(name=PEOPLE_ROOT, type=AccountType.asset))
        session.commit()
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "account", "add", "Groceries")
    return session_factory


# --- The pure rules ---------------------------------------------------------


def _account(account_id: int, name: str, parent_id: int | None = None, iban: str | None = None) -> Account:
    return Account(id=account_id, name=name, type=AccountType.asset, parent_id=parent_id, iban=iban)


@pytest.mark.parametrize(
    ("parents", "start", "chain"),
    [
        ({1: None, 2: 1, 3: 2}, 3, [3, 2, 1]),
        ({1: None}, 1, [1]),
        ({1: 2, 2: 1, 3: 1}, 3, [3, 1, 2]),
    ],
)
def test_ancestors_walks_up_and_stops_at_an_id_already_seen(
    parents: dict[int, int | None], start: int, chain: list[int]
) -> None:
    assert ancestors(parents, start) == chain


@pytest.mark.parametrize("child_parent", [None, 3], ids=["before the write", "after the write"])
def test_cycle_break_names_the_accounts_between_parent_and_child(child_parent: int | None) -> None:
    food, bakery = _account(1, "Food"), _account(3, "Bakery", 2)

    broken = cycle_break(food, bakery, {1: child_parent, 2: 1, 3: 2})

    assert broken is not None
    assert isinstance(broken.error, ParentInsideAccount)
    assert str(broken.error) == "Account 'Food' cannot go under 'Bakery', which is inside it"
    assert broken.rows == (RowRef("accounts", 3), RowRef("accounts", 2))
    assert broken.column == "parent_id"
    assert cycle_break(bakery, food, {1: None, 2: 1, 3: 2}) is None


def test_cycle_break_refuses_an_account_as_its_own_parent() -> None:
    food = _account(1, "Food")

    broken = cycle_break(food, food, {1: None})

    assert broken is not None
    assert broken.rows == ()


def test_iban_break_ignores_spaces_and_case_but_not_the_account_itself() -> None:
    accounts = [_account(1, "Cash"), _account(2, "Savings", iban=_SPACED)]

    broken = iban_break(_PACKED.lower(), None, accounts)

    assert broken is not None
    assert str(broken.error) == f"IBAN {_PACKED.lower()} already exists as {_SPACED} on Savings"
    assert (broken.rows, broken.column) == ((RowRef("accounts", 2),), "iban")
    assert iban_break(_PACKED, 2, accounts) is None
    assert iban_break("DE02120300000000202051", None, accounts) is None


def test_an_exact_duplicate_iban_keeps_its_message() -> None:
    assert str(DuplicateIBAN(_SPACED, _SPACED, "Savings")) == f"IBAN {_SPACED} already exists"
    assert str(DuplicateIBAN(_SPACED)) == f"IBAN {_SPACED} already exists"


# --- Postings and rules on an account with sub-accounts ---------------------


def test_redoing_a_record_is_refused_once_its_account_has_a_child(ledger: sessionmaker) -> None:
    _record(ledger, "Groceries")
    _ok(ledger, "undo")
    _ok(ledger, "account", "add", "Bakery", "--parent", "Groceries")

    assert _refused(ledger, "redo") == (
        "Error: Cannot redo group 3 (record 2026-03-05 Corner shop 80): "
        "Account 'Groceries' has sub-accounts and cannot hold postings, "
        "because of group 5 (account add Bakery). Undo 5 first.\n"
    )
    error = Redo(ledger()).execute().unwrap_err()
    assert isinstance(error, UndoBlocked)
    assert (error.reason, error.blockers) == (BlockReason.tree, (Blocker(5, "account add Bakery"),))

    # Once the child is gone the redo goes through. It is named by its undo
    # group: a bare redo would bring the child back.
    _ok(ledger, "undo", "5")
    _ok(ledger, "undo", "4")
    assert "Corner shop" in _ok(ledger, "ledger-entries", "list", "Groceries", "--from", "2026-03-01", "--to", "2026-03-31")


def test_every_child_in_the_way_is_named(ledger: sessionmaker) -> None:
    _record(ledger, "Groceries")
    _ok(ledger, "undo")
    _ok(ledger, "account", "add", "Bakery", "--parent", "Groceries")
    _ok(ledger, "account", "add", "Market", "--parent", "Groceries")

    assert _refused(ledger, "redo").endswith(
        "because of groups 6 (account add Market), 5 (account add Bakery). Undo 6, then 5 first.\n"
    )


def test_a_child_no_group_recorded_is_named_by_table_and_id(ledger: sessionmaker) -> None:
    _record(ledger, "Groceries")
    _ok(ledger, "undo")
    groceries = _account_id(ledger, "Groceries")
    with ledger() as session:
        child = Account(name="Bakery", type=AccountType.expense, parent_id=groceries)
        session.add(child)
        session.commit()
        child_id = child.id

    assert _refused(ledger, "redo").endswith(f"cannot hold postings, because of accounts {child_id}.\n")


def test_undoing_a_retirement_is_refused_once_the_rules_account_has_a_child(
    ledger: sessionmaker, tmp_path: Path
) -> None:
    _apply_rules(ledger, tmp_path, "Groceries")
    _apply_rules(ledger, tmp_path, None)
    retirement = _newest_group(ledger)
    _ok(ledger, "account", "add", "Bakery", "--parent", "Groceries")
    child = _newest_group(ledger)

    output = _refused(ledger, "undo", str(retirement))

    assert "Account 'Groceries' has sub-accounts, so no rule can send lines to it" in output
    assert f"because of group {child} (account add Bakery). Undo {child} first." in output


def test_redoing_an_added_rule_is_refused_once_its_account_has_a_child(
    ledger: sessionmaker, tmp_path: Path
) -> None:
    _apply_rules(ledger, tmp_path, "Groceries")
    _ok(ledger, "undo")
    _ok(ledger, "account", "add", "Bakery", "--parent", "Groceries")

    assert "no rule can send lines to it" in _refused(ledger, "redo")


# --- Accounts brought back --------------------------------------------------


def test_redoing_a_child_is_refused_once_its_parent_has_postings(ledger: sessionmaker) -> None:
    _ok(ledger, "account", "add", "Bakery", "--parent", "Groceries")
    _ok(ledger, "undo")
    _record(ledger, "Groceries")
    posting = _newest_group(ledger)

    output = _refused(ledger, "redo")

    assert "Account 'Groceries' already has postings and cannot become a parent" in output
    assert f"because of group {posting} (record 2026-03-05 Corner shop 80). Undo {posting} first." in output


def test_redoing_a_child_is_refused_once_a_rule_sends_to_its_parent(
    ledger: sessionmaker, tmp_path: Path
) -> None:
    _ok(ledger, "account", "add", "Bakery", "--parent", "Groceries")
    _ok(ledger, "undo")
    _apply_rules(ledger, tmp_path, "Groceries")
    applied = _newest_group(ledger)

    output = _refused(ledger, "redo")

    assert "Account 'Groceries' is where a rule sends lines and cannot become a parent" in output
    assert f"because of group {applied} (classification-rules load" in output


def test_redoing_a_child_of_a_bucket_is_refused(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", UNCLASSIFIED_EXPENSE)
    bucket = _account_id(session_factory, UNCLASSIFIED_EXPENSE)

    # Below the use case, as a group recorded before account add refused this.
    def add_under_the_bucket(ctx: DbTransactionContext):
        ctx.label = "account add Odds"
        return add_account_service(ctx, "Odds", AccountType.expense, None, bucket)

    DbTransaction(session_factory()).execute(add_under_the_bucket).unwrap()
    _ok(session_factory, "undo")

    assert _refused(session_factory, "redo") == (
        "Error: Cannot redo group 2 (account add Odds): "
        "Account 'Unclassified Expense' is one of kohle's buckets and cannot have sub-accounts.\n"
    )


def test_redoing_an_account_whose_iban_was_respelled_elsewhere_is_refused(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "Savings", "--type", "asset", "--iban", _SPACED)
    _ok(session_factory, "undo")
    _ok(session_factory, "account", "add", "Spare", "--type", "asset", "--iban", _PACKED)

    assert _refused(session_factory, "redo") == (
        "Error: Cannot redo group 1 (account add Savings): "
        f"IBAN {_SPACED} already exists as {_PACKED} on Spare, "
        "because of group 3 (account add Spare). Undo 3 first.\n"
    )


def test_naming_the_undo_group_is_refused_as_a_redo_is(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "Savings", "--type", "asset", "--iban", _SPACED)
    _ok(session_factory, "undo")
    _ok(session_factory, "account", "add", "Spare", "--type", "asset", "--iban", _PACKED)

    error = Undo(session_factory()).execute(2).unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert (error.reason, error.redo) == (BlockReason.tree, True)


# --- A ledger already broken elsewhere --------------------------------------


@pytest.fixture
def broken_ledger(ledger: sessionmaker, tmp_path: Path) -> sessionmaker:
    """Groceries holds a posting and a rule, and has a sub-account all the same,
    written as history from before these checks."""
    _ok(ledger, "account", "add", "Rent")
    _record(ledger, "Groceries")
    _apply_rules(ledger, tmp_path, "Groceries")
    groceries = _account_id(ledger, "Groceries")
    with ledger() as session:
        session.add(Account(name="Bakery", type=AccountType.expense, parent_id=groceries))
        session.commit()
    return ledger


def test_an_unrelated_cap_is_still_undone_and_redone(broken_ledger: sessionmaker) -> None:
    _ok(broken_ledger, "spending-cap", "set", "Rent", "900", "day 1", "--from", "2026-01-01")

    _ok(broken_ledger, "undo")
    _ok(broken_ledger, "redo")

    assert "900.00" in _ok(broken_ledger, "spending-cap", "list")


def test_an_unrelated_entry_and_account_are_still_undone_and_redone(broken_ledger: sessionmaker) -> None:
    _record(broken_ledger, "Rent", "March rent")
    _ok(broken_ledger, "undo")
    _ok(broken_ledger, "redo")
    _ok(broken_ledger, "account", "add", "Heating", "--iban", _PACKED)
    _ok(broken_ledger, "undo")
    _ok(broken_ledger, "redo")

    assert "March rent" in _ok(broken_ledger, "ledger-entries", "list", "Rent", "--from", "2026-03-01", "--to", "2026-03-31")
