"""`account rename`: the first edit use case.

Issue 146. Design `dev/design/edit-and-update.md` §13.1.
"""

import pytest
from click.testing import CliRunner
from click.testing import Result as CliResult
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from kohle.app.cli.cli import cli
from kohle.db.connection import base
from kohle.domain.domain_errors import AccountIdNotFound, DuplicateAccountName
from kohle.domain.models import Account, AccountType, Operation, OperationGroup
from kohle.use_cases.accounts import (
    KOHLE_ACCOUNT_NAMES,
    PEOPLE_ROOT,
    AddAccount,
    FindAccountId,
    RenameAccount,
)
from kohle.use_cases.edits import Edited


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


def _id(session_factory: sessionmaker, name: str) -> int:
    return FindAccountId(session_factory()).execute(name).unwrap()


def _add(session_factory: sessionmaker, name: str) -> None:
    AddAccount(session_factory()).execute(name, AccountType.expense).unwrap()


def _groups(session_factory: sessionmaker) -> list[str]:
    with session_factory() as session:
        return list(session.scalars(select(OperationGroup.label).order_by(OperationGroup.id)))


def _names(session_factory: sessionmaker) -> set[str]:
    with session_factory() as session:
        return set(session.scalars(select(Account.name).where(Account.deleted_at.is_(None))))


def test_edited_is_changed_only_when_the_values_differ() -> None:
    assert Edited("a", "b").changed
    assert not Edited("a", "a").changed
    assert not Edited(None, None).changed


def test_a_rename_is_one_labelled_group_with_one_update(session_factory: sessionmaker) -> None:
    _add(session_factory, "Groceris")
    account_id = _id(session_factory, "Groceris")

    edited = RenameAccount(session_factory()).execute(account_id, "  Groceries ").unwrap()

    assert edited == Edited("Groceris", "Groceries")
    assert _names(session_factory) == {"Groceries"}
    assert _groups(session_factory) == ["account add Groceris", "account rename Groceris → Groceries"]
    with session_factory() as session:
        (op,) = session.scalars(select(Operation).where(Operation.action == "update")).all()
        assert (op.entity_type, op.entity_id, op.field) == ("accounts", account_id, "name")
        assert (op.state, op.after_state) == ("Groceris", "Groceries")


def test_figures_follow_the_new_name_and_undo_and_redo_move_them_back(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", PEOPLE_ROOT, "--type", "asset")
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "account", "add", "Groceris")
    _ok(session_factory, "record", "2026-03-05", "Corner shop", "80", "--from", "Checking", "--to", "Groceris")
    _ok(session_factory, "spending-cap", "set", "Groceris", "200", "day 1", "--from", "2026-01-01")

    def figures(name: str) -> list[str]:
        return [
            _ok(session_factory, "report", "balance", name),
            _ok(session_factory, "ledger-entries", "list", name, "--from", "2026-03-01", "--to", "2026-03-31"),
            _ok(session_factory, "spending-cap", "list"),
        ]

    before = figures("Groceris")

    assert _ok(session_factory, "account", "rename", "Groceris", "Groceries") == "Renamed account Groceris to Groceries\n"
    balance, entries, caps = figures("Groceries")
    assert (balance, entries) == (before[0], before[1])
    assert caps.split() == before[2].replace("Groceris", "Groceries").split()

    _ok(session_factory, "undo")
    assert figures("Groceris") == before
    assert _kohle(session_factory, "report", "balance", "Groceries").exit_code == 1

    _ok(session_factory, "redo")
    assert figures("Groceries") == [balance, entries, caps]
    assert _kohle(session_factory, "report", "balance", "Groceris").exit_code == 1


@pytest.mark.parametrize("name", ["Food", "  Food  "])
def test_renaming_to_the_current_name_writes_nothing(session_factory: sessionmaker, name: str) -> None:
    _add(session_factory, "Food")
    listed = _ok(session_factory, "history")
    before = _snapshot(session_factory)

    output = _ok(session_factory, "account", "rename", "Food", name)

    assert output == "Account Food already has that name; nothing changed\n"
    assert _ok(session_factory, "history") == listed
    assert _snapshot(session_factory) == before


@pytest.mark.parametrize("reserved", KOHLE_ACCOUNT_NAMES)
def test_renaming_a_reserved_account_to_its_own_name_is_a_quiet_no_op(
    session_factory: sessionmaker, reserved: str
) -> None:
    _add(session_factory, reserved)
    before = _snapshot(session_factory)

    _ok(session_factory, "account", "rename", reserved, reserved)

    assert _snapshot(session_factory) == before


@pytest.mark.parametrize("name", ["", "   "])
def test_an_empty_name_is_refused(session_factory: sessionmaker, name: str) -> None:
    _add(session_factory, "Food")

    assert _refused(session_factory, "account", "rename", "Food", name) == "Error: Account name cannot be empty\n"


def test_a_name_held_by_another_account_is_refused(session_factory: sessionmaker) -> None:
    _add(session_factory, "Food")
    _add(session_factory, "Rent")

    assert _refused(session_factory, "account", "rename", "Food", " Rent ") == "Error: Account Rent already exists\n"
    res = RenameAccount(session_factory()).execute(_id(session_factory, "Food"), "Rent")
    assert isinstance(res.unwrap_err(), DuplicateAccountName)


def test_a_name_freed_by_an_undone_account_can_be_taken(session_factory: sessionmaker) -> None:
    _add(session_factory, "Food")
    _add(session_factory, "Rent")
    _ok(session_factory, "undo")

    _ok(session_factory, "account", "rename", "Food", "Rent")

    assert _names(session_factory) == {"Rent"}


@pytest.mark.parametrize("people_exists", [False, True])
@pytest.mark.parametrize("reserved", KOHLE_ACCOUNT_NAMES)
def test_renaming_to_a_reserved_name_is_refused(
    session_factory: sessionmaker, reserved: str, people_exists: bool
) -> None:
    _add(session_factory, "Friends")
    if people_exists:
        _add(session_factory, PEOPLE_ROOT)

    output = _refused(session_factory, "account", "rename", "Friends", reserved)

    assert output == f"Error: {reserved!r} is reserved: kohle finds its own account by that name\n"


@pytest.mark.parametrize("new", ["Friends", "Unclassified Income", "Pending Remittances"])
@pytest.mark.parametrize("reserved", [PEOPLE_ROOT, "Unclassified Expense"])
def test_renaming_a_reserved_account_is_refused(session_factory: sessionmaker, reserved: str, new: str) -> None:
    _add(session_factory, reserved)

    output = _refused(session_factory, "account", "rename", reserved, new)

    assert output == f"Error: {reserved!r} is kohle's own account and cannot be renamed\n"


def test_reserved_names_match_case_and_add_account_still_accepts_them(session_factory: sessionmaker) -> None:
    _add(session_factory, "Friends")

    _ok(session_factory, "account", "rename", "Friends", "people")
    _ok(session_factory, "account", "add", PEOPLE_ROOT, "--type", "asset")

    assert _names(session_factory) == {"people", PEOPLE_ROOT}


def test_a_lookup_miss_and_a_stale_id_are_refused(session_factory: sessionmaker) -> None:
    assert _refused(session_factory, "account", "rename", "Groceris", "Groceries") == (
        "Error: Account 'Groceris' not found\n"
    )
    _add(session_factory, "Food")
    account_id = _id(session_factory, "Food")
    _ok(session_factory, "undo")
    before = _snapshot(session_factory)

    res = RenameAccount(session_factory()).execute(account_id, "Meals")

    assert isinstance(res.unwrap_err(), AccountIdNotFound)
    assert _snapshot(session_factory) == before


def test_a_missing_argument_is_a_usage_error(session_factory: sessionmaker) -> None:
    assert _kohle(session_factory, "account", "rename", "Food").exit_code == 2


def test_undo_is_refused_once_another_account_has_taken_the_old_name(session_factory: sessionmaker) -> None:
    _add(session_factory, "Food")
    _ok(session_factory, "account", "rename", "Food", "Meals")
    _add(session_factory, "Food")

    output = _refused(session_factory, "undo", "2")

    assert "holds the same unique key" in output
    assert "group 3 (account add Food)" in output
