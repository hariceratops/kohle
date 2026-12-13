"""`account move`, and the parent refusals it shares with `account add`.

Issue 149. Design `dev/design/edit-and-update.md` §5, §9, §13.1 and §16.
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
    AccountIdNotFound,
    Blocker,
    BlockReason,
    KohleAccountFixed,
    MoveAcrossPeople,
    ParentHasPostings,
    ParentInsideAccount,
    UndoBlocked,
)
from kohle.domain.models import Account, AccountType, Operation, OperationGroup
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import DbTransaction
from kohle.services.account_services import add_account_service
from kohle.use_cases.accounts import (
    BUCKET_NAMES,
    KOHLE_ACCOUNT_NAMES,
    PEOPLE_ROOT,
    UNCLASSIFIED_EXPENSE,
    FindAccountId,
    MoveAccount,
)
from kohle.use_cases.edits import Edited
from kohle.use_cases.operations import Redo, Undo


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


def _parent(session_factory: sessionmaker, name: str) -> str | None:
    with session_factory() as session:
        account = session.scalars(select(Account).where(Account.name == name, Account.deleted_at.is_(None))).one()
        return None if account.parent is None else account.parent.name


def _labels(session_factory: sessionmaker) -> list[str]:
    with session_factory() as session:
        return list(session.scalars(select(OperationGroup.label).order_by(OperationGroup.id)))


def _newest_group(session_factory: sessionmaker) -> int:
    with session_factory() as session:
        return max(session.scalars(select(OperationGroup.id)))


def _add(session_factory: sessionmaker, name: str, parent: str | None = None) -> None:
    _ok(session_factory, "account", "add", name, *(["--parent", parent] if parent else []))


def _record(session_factory: sessionmaker, to: str) -> None:
    _ok(session_factory, "record", "2026-03-05", "Corner shop", "80", "--from", "Checking", "--to", to)


def _apply_rules(session_factory: sessionmaker, tmp_path: Path, account: str | None) -> None:
    """Replace the rules with one sending to `account`, or with none."""
    path = tmp_path / "rules.toml"
    path.write_text(f'[[rule]]\naccount = "{account}"\n[rule.when]\nany_field = "REWE"\n' if account else "")
    _ok(session_factory, "classification-rules", "load", str(path), "--yes")


def _add_below_the_use_case(session_factory: sessionmaker, name: str, parent: str) -> None:
    """A placement `account add` now refuses, as recorded before it did."""
    parent_id = _id(session_factory, parent)

    def use_case(ctx: DbTransactionContext):
        ctx.label = f"account add {name}"
        return add_account_service(ctx, name, AccountType.expense, None, parent_id)

    DbTransaction(session_factory()).execute(use_case).unwrap()


@pytest.fixture
def ledger(session_factory: sessionmaker) -> sessionmaker:
    """Checking, and Food, Home and Groceries as expense leaves under no parent."""
    # The migration seeds People without a group, and the lot replay needs it.
    with session_factory() as session:
        session.add(Account(name=PEOPLE_ROOT, type=AccountType.asset))
        session.commit()
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    for name in ("Food", "Home", "Groceries"):
        _add(session_factory, name)
    return session_factory


# --- Moving -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("old", "new", "label"),
    [
        (None, "Home", "account move Groceries: - → Home"),
        ("Food", "Home", "account move Groceries: Food → Home"),
        ("Food", None, "account move Groceries: Food → -"),
    ],
    ids=["from the top", "between parents", "to the top"],
)
def test_a_move_is_one_labelled_group_that_undoes_and_redoes(
    ledger: sessionmaker, old: str | None, new: str | None, label: str
) -> None:
    if old:
        _ok(ledger, "account", "move", "Groceries", old)
    account_id = _id(ledger, "Groceries")
    old_id = None if old is None else _id(ledger, old)
    new_id = None if new is None else _id(ledger, new)
    groups = len(_labels(ledger))

    edited = MoveAccount(ledger()).execute(account_id, new_id).unwrap()

    assert edited == Edited(old_id, new_id)
    assert _parent(ledger, "Groceries") == new
    assert _labels(ledger)[groups:] == [label]
    with ledger() as session:
        op = session.scalars(select(Operation).order_by(Operation.id.desc()).limit(1)).one()
        assert (op.action, op.entity_type, op.entity_id, op.field) == ("update", "accounts", account_id, "parent_id")

    _ok(ledger, "undo")
    assert _parent(ledger, "Groceries") == old
    _ok(ledger, "redo")
    assert _parent(ledger, "Groceries") == new


def test_the_cli_says_what_it_did(ledger: sessionmaker) -> None:
    assert _ok(ledger, "account", "move", "Groceries", "Home") == "Moved Groceries under Home\n"
    assert _ok(ledger, "account", "move", "Groceries", "--top-level") == "Moved Groceries to the top level\n"


def test_types_need_not_match_and_the_subtree_comes_along(ledger: sessionmaker) -> None:
    _add(ledger, "Bakery", "Groceries")
    _record(ledger, "Bakery")

    _ok(ledger, "account", "add", "Envelope", "--type", "asset")
    _ok(ledger, "account", "move", "Groceries", "Envelope")

    assert _parent(ledger, "Groceries") == "Envelope"
    assert _parent(ledger, "Bakery") == "Groceries"
    assert "80.00" in _ok(ledger, "report", "balance", "Envelope")


def test_an_account_with_postings_and_a_rule_can_move(ledger: sessionmaker, tmp_path: Path) -> None:
    _record(ledger, "Groceries")
    _apply_rules(ledger, tmp_path, "Groceries")

    _ok(ledger, "account", "move", "Groceries", "Home")

    assert _parent(ledger, "Groceries") == "Home"


@pytest.mark.parametrize(
    ("setup", "args", "message"),
    [
        ([], ["Groceries", "--top-level"], "Groceries is already at the top level; nothing changed\n"),
        (
            [["account", "move", "Groceries", "Home"]],
            ["Groceries", "Home"],
            "Groceries is already under Home; nothing changed\n",
        ),
        ([], [PEOPLE_ROOT, "--top-level"], "People is already at the top level; nothing changed\n"),
    ],
)
def test_moving_to_the_current_parent_writes_nothing(
    ledger: sessionmaker, setup: list[list[str]], args: list[str], message: str
) -> None:
    for command in setup:
        _ok(ledger, *command)
    before = _snapshot(ledger)

    assert _ok(ledger, "account", "move", *args) == message
    assert _snapshot(ledger) == before


@pytest.mark.parametrize("args", [["Groceries"], ["Groceries", "Home", "--top-level"]], ids=["neither", "both"])
def test_exactly_one_of_parent_and_top_level_is_required(ledger: sessionmaker, args: list[str]) -> None:
    before = _snapshot(ledger)

    assert _kohle(ledger, "account", "move", *args).exit_code == 2
    assert _snapshot(ledger) == before


@pytest.mark.parametrize("args", [["Nope", "Home"], ["Groceries", "Nope"]], ids=["account", "parent"])
def test_a_lookup_miss_is_refused(ledger: sessionmaker, args: list[str]) -> None:
    assert _refused(ledger, "account", "move", *args) == "Error: Account 'Nope' not found\n"


@pytest.mark.parametrize("stale", ["account", "parent"])
def test_a_stale_id_is_refused(ledger: sessionmaker, stale: str) -> None:
    _add(ledger, "Gone")
    gone = _id(ledger, "Gone")
    _ok(ledger, "undo")
    ids = (gone, _id(ledger, "Home")) if stale == "account" else (_id(ledger, "Home"), gone)
    before = _snapshot(ledger)

    error = MoveAccount(ledger()).execute(*ids).unwrap_err()

    assert isinstance(error, AccountIdNotFound)
    assert error.account_id == gone
    assert _snapshot(ledger) == before


# --- Refusals ---------------------------------------------------------------


def test_a_parent_with_postings_is_refused(ledger: sessionmaker) -> None:
    _record(ledger, "Food")

    assert _refused(ledger, "account", "move", "Groceries", "Food") == (
        "Error: Account 'Food' already has postings and cannot become a parent; "
        "its postings would be stranded on it\n"
    )
    error = MoveAccount(ledger()).execute(_id(ledger, "Groceries"), _id(ledger, "Food")).unwrap_err()
    assert isinstance(error, ParentHasPostings)


def test_a_rule_target_is_refused_as_a_parent_until_the_rule_is_retired(
    ledger: sessionmaker, tmp_path: Path
) -> None:
    _apply_rules(ledger, tmp_path, "Food")

    assert "is where a rule sends lines" in _refused(ledger, "account", "move", "Groceries", "Food")
    assert "is where a rule sends lines" in _refused(ledger, "account", "add", "Bakery", "--parent", "Food")

    _apply_rules(ledger, tmp_path, None)
    _ok(ledger, "account", "move", "Groceries", "Food")
    _add(ledger, "Bakery", "Food")


@pytest.mark.parametrize("bucket", BUCKET_NAMES)
def test_a_bucket_is_refused_as_a_parent(ledger: sessionmaker, bucket: str) -> None:
    _add(ledger, bucket)
    message = f"Error: Account {bucket!r} is one of kohle's buckets and cannot have sub-accounts\n"

    assert _refused(ledger, "account", "move", "Groceries", bucket) == message
    assert _refused(ledger, "account", "add", "Bakery", "--parent", bucket) == message


def test_add_account_reports_postings_before_a_rule(ledger: sessionmaker, tmp_path: Path) -> None:
    _record(ledger, "Food")
    _apply_rules(ledger, tmp_path, "Food")

    assert "already has postings" in _refused(ledger, "account", "add", "Bakery", "--parent", "Food")


@pytest.mark.parametrize("parent", ["Food", "Groceries", "Bakery"], ids=["itself", "a child", "a grandchild"])
def test_a_cycle_is_refused(ledger: sessionmaker, parent: str) -> None:
    _ok(ledger, "account", "move", "Groceries", "Food")
    _add(ledger, "Bakery", "Groceries")

    assert _refused(ledger, "account", "move", "Food", parent) == (
        f"Error: Account 'Food' cannot go under {parent!r}, which is inside it\n"
    )
    error = MoveAccount(ledger()).execute(_id(ledger, "Food"), _id(ledger, parent)).unwrap_err()
    assert isinstance(error, ParentInsideAccount)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["Home", PEOPLE_ROOT], "Account 'Home' cannot move into People"),
        (["Home", "Anna"], "Account 'Home' cannot move into People"),
        (["Anna", "Home"], "Account 'Anna' cannot move out of People"),
        (["Anna", "--top-level"], "Account 'Anna' cannot move out of People"),
    ],
)
def test_the_people_subtree_is_closed_both_ways(ledger: sessionmaker, args: list[str], message: str) -> None:
    _add(ledger, "Anna", PEOPLE_ROOT)

    assert _refused(ledger, "account", "move", *args) == (
        f"Error: {message}: People decides net worth for every past date\n"
    )


def test_a_move_within_people_is_allowed(ledger: sessionmaker) -> None:
    _add(ledger, "Family", PEOPLE_ROOT)
    _add(ledger, "Anna", PEOPLE_ROOT)

    _ok(ledger, "account", "move", "Anna", "Family")
    _ok(ledger, "account", "move", "Anna", PEOPLE_ROOT)

    assert _parent(ledger, "Anna") == PEOPLE_ROOT
    error = MoveAccount(ledger()).execute(_id(ledger, "Anna"), None).unwrap_err()
    assert isinstance(error, MoveAcrossPeople)


@pytest.mark.parametrize("name", KOHLE_ACCOUNT_NAMES)
def test_kohles_own_accounts_cannot_move(ledger: sessionmaker, name: str) -> None:
    if name != PEOPLE_ROOT:
        _add(ledger, name)

    assert _refused(ledger, "account", "move", name, "Home") == (
        f"Error: {name!r} is kohle's own account and cannot be moved\n"
    )
    error = MoveAccount(ledger()).execute(_id(ledger, name), _id(ledger, "Home")).unwrap_err()
    assert isinstance(error, KohleAccountFixed)


# --- Undo and redo of a move ------------------------------------------------


def test_undoing_a_move_is_refused_once_the_old_parent_has_postings(ledger: sessionmaker) -> None:
    _ok(ledger, "account", "move", "Groceries", "Food")
    _ok(ledger, "account", "move", "Groceries", "Home")
    move = _newest_group(ledger)
    _record(ledger, "Food")
    record = _newest_group(ledger)

    assert _refused(ledger, "undo", str(move)) == (
        f"Error: Cannot undo group {move} (account move Groceries: Food → Home): "
        "Account 'Food' already has postings and cannot become a parent; its postings would be stranded on it, "
        f"because of group {record} (record 2026-03-05 Corner shop 80). Undo {record} first.\n"
    )
    error = Undo(ledger()).execute(move).unwrap_err()
    assert isinstance(error, UndoBlocked)
    assert (error.reason, error.blockers) == (BlockReason.tree, (Blocker(record, "record 2026-03-05 Corner shop 80"),))


def test_redoing_a_record_is_refused_once_a_move_gave_its_account_a_child(ledger: sessionmaker) -> None:
    _record(ledger, "Food")
    record = _newest_group(ledger)
    _ok(ledger, "undo")
    _ok(ledger, "account", "move", "Groceries", "Food")
    move = _newest_group(ledger)

    assert _refused(ledger, "redo") == (
        f"Error: Cannot redo group {record} (record 2026-03-05 Corner shop 80): "
        "Account 'Food' has sub-accounts and cannot hold postings, "
        f"because of group {move} (account move Groceries: - → Food). Undo {move} first.\n"
    )


def test_redoing_a_move_that_would_close_a_cycle_is_refused(ledger: sessionmaker) -> None:
    _ok(ledger, "account", "move", "Food", "Home")
    first = _newest_group(ledger)
    _ok(ledger, "undo")
    _ok(ledger, "account", "move", "Home", "Food")
    second = _newest_group(ledger)

    assert _refused(ledger, "redo") == (
        f"Error: Cannot redo group {first} (account move Food: - → Home): "
        "Account 'Food' cannot go under 'Home', which is inside it, "
        f"because of group {second} (account move Home: - → Food). Undo {second} first.\n"
    )
    error = Redo(ledger()).execute().unwrap_err()
    assert isinstance(error, UndoBlocked)
    assert (error.reason, error.blockers) == (
        BlockReason.tree,
        (Blocker(second, "account move Home: - → Food"),),
    )


def test_undoing_a_move_that_would_close_a_cycle_is_refused(ledger: sessionmaker) -> None:
    _ok(ledger, "account", "move", "Food", "Home")
    _ok(ledger, "account", "move", "Food", "--top-level")
    out = _newest_group(ledger)
    _ok(ledger, "account", "move", "Home", "Food")
    under = _newest_group(ledger)

    output = _refused(ledger, "undo", str(out))

    assert "Account 'Food' cannot go under 'Home', which is inside it" in output
    assert f"because of group {under} (account move Home: - → Food). Undo {under} first." in output


def test_undoing_a_move_is_refused_once_a_rule_sends_to_the_old_parent(
    ledger: sessionmaker, tmp_path: Path
) -> None:
    _ok(ledger, "account", "move", "Groceries", "Food")
    _ok(ledger, "account", "move", "Groceries", "Home")
    move = _newest_group(ledger)
    _apply_rules(ledger, tmp_path, "Food")
    applied = _newest_group(ledger)

    output = _refused(ledger, "undo", str(move))

    assert "Account 'Food' is where a rule sends lines and cannot become a parent" in output
    assert f"because of group {applied} (classification-rules load" in output


def test_undoing_a_move_out_of_a_bucket_is_refused(ledger: sessionmaker) -> None:
    _add(ledger, UNCLASSIFIED_EXPENSE)
    _add_below_the_use_case(ledger, "Odds", UNCLASSIFIED_EXPENSE)
    _ok(ledger, "account", "move", "Odds", "--top-level")
    move = _newest_group(ledger)

    assert _refused(ledger, "undo") == (
        f"Error: Cannot undo group {move} (account move Odds: Unclassified Expense → -): "
        "Account 'Unclassified Expense' is one of kohle's buckets and cannot have sub-accounts.\n"
    )


def test_a_reverted_move_does_not_check_the_ibans(session_factory: sessionmaker) -> None:
    # Two spellings of one IBAN, as history from before the check, must not
    # block a revert that touches only the parent.
    with session_factory() as session:
        session.add(Account(name="Savings", type=AccountType.asset, iban="DE89 3704 0044 0532 0130 00"))
        session.add(Account(name="Spare", type=AccountType.asset, iban="DE89370400440532013000"))
        session.commit()
    _add(session_factory, "Cash")
    _ok(session_factory, "account", "move", "Spare", "Cash")

    _ok(session_factory, "undo")
    _ok(session_factory, "redo")

    assert _parent(session_factory, "Spare") == "Cash"


# --- Giving an account with entries a child ---------------------------------


def test_an_account_with_entries_gets_a_child_through_a_new_parent(ledger: sessionmaker) -> None:
    _record(ledger, "Groceries")
    assert "already has postings" in _refused(ledger, "account", "add", "Bakery", "--parent", "Groceries")

    _ok(ledger, "account", "rename", "Groceries", "Groceries until April")
    _add(ledger, "Groceries")
    _ok(ledger, "account", "move", "Groceries until April", "Groceries")
    _add(ledger, "Bakery", "Groceries")

    assert "80.00" in _ok(ledger, "report", "balance", "Groceries")

    # Reversible, newest first.
    first = _newest_group(ledger) - 3
    for group in range(first + 3, first - 1, -1):
        _ok(ledger, "undo", str(group))
    assert _parent(ledger, "Groceries") is None
    assert "Corner shop" in _ok(ledger, "ledger-entries", "list", "Groceries", "--from", "2026-03-01", "--to", "2026-03-31")
