"""Undo and redo through the use cases and the CLI.

Issue 139-144. Design `dev/design/undo-delete-edit.md` §17.3.
So far undo reverts updates, and the creations in settings, state, caps,
sampling rules, prices and price bindings (issues 139, 140).
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from click.testing import CliRunner
from click.testing import Result as CliResult
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from kohle.app.cli.cli import cli
from kohle.core.result import Result
from kohle.db.connection import base
from kohle.domain.domain_errors import (
    Blocker,
    BlockReason,
    NothingToRedo,
    NothingToUndo,
    UndoBlocked,
)
from kohle.domain.models import (
    START,
    Account,
    AccountType,
    JournalEntry,
    JournalLine,
    OperationGroup,
    PriceBinding,
    StateEntry,
    UnitKind,
)
from kohle.domain.row_ref import RowRef
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import DbTransaction
from kohle.services.journal_services import LineSpec, add_journal_entry_service
from kohle.services.revert_services import (
    restore_row_service,
    soft_delete_row_service,
)
from kohle.use_cases import operations, settings
from kohle.use_cases.accounts import PEOPLE_ROOT, AddAccount
from kohle.use_cases.bundesland import MoveState
from kohle.use_cases.operations import ListOperations, Redo, Reverted, Undo
from kohle.use_cases.prices import ListPriceTargets, SetPriceSource
from kohle.use_cases.units import AddUnit


def _kohle(session_factory: sessionmaker, *args: str) -> CliResult:
    return CliRunner().invoke(cli, list(args), obj=session_factory)


def _ok(session_factory: sessionmaker, *args: str) -> str:
    result = _kohle(session_factory, *args)
    assert result.exit_code == 0, result.output
    return result.output


def _set_cap(session_factory: sessionmaker, amount: str) -> None:
    _ok(session_factory, "set-cap", "Groceries", amount, "day 1", "--from", "2026-01-01")


def _snapshot(session_factory: sessionmaker) -> dict[str, list[tuple]]:
    with session_factory() as session:
        return {
            table.name: [tuple(row) for row in session.execute(select(table).order_by(table.c.id))]
            for table in base.metadata.sorted_tables
        }


def _refused(session_factory: sessionmaker, *args: str) -> str:
    """Run a command expected to be refused, check it wrote nothing (not even a
    group), and return its message."""
    before = _snapshot(session_factory)
    result = _kohle(session_factory, *args)
    assert result.exit_code == 1, result.output
    assert _snapshot(session_factory) == before
    return result.output


def _cap(session_factory: sessionmaker) -> str:
    return _ok(session_factory, "list-caps").splitlines()[2].split()[2]


@pytest.fixture
def capped(session_factory: sessionmaker) -> sessionmaker:
    """Group 1 adds Groceries, group 2 creates its cap of 200, group 3 raises it
    to 250."""
    # The migration seeds People without a group; adding it here directly keeps
    # the group numbers the same.
    with session_factory() as session:
        session.add(Account(name=PEOPLE_ROOT, type=AccountType.asset))
        session.commit()
    _ok(session_factory, "add-account", "Groceries")
    _set_cap(session_factory, "200")
    _set_cap(session_factory, "250")
    return session_factory


def test_undo_restores_the_cap_and_redo_puts_the_raise_back(capped: sessionmaker) -> None:
    assert _ok(capped, "undo") == "Undid group 3: set-cap Groceries 250 from 2026-01-01\n"
    assert _cap(capped) == "200.00"

    assert _ok(capped, "redo") == "Redid group 3: set-cap Groceries 250 from 2026-01-01\n"
    assert _cap(capped) == "250.00"

    # The redone write is live again, so a bare undo takes it once more.
    assert _ok(capped, "undo") == "Undid group 3: set-cap Groceries 250 from 2026-01-01\n"
    assert _cap(capped) == "200.00"


def test_each_revert_is_one_group_linked_to_what_it_reverted(capped: sessionmaker) -> None:
    undone = Undo(capped()).execute(3).unwrap()
    redone = Redo(capped()).execute().unwrap()

    label = "set-cap Groceries 250 from 2026-01-01"
    assert undone == Reverted(group_id=4, reverted_group_id=3, base_group_id=3, label=label, redo=False)
    assert redone == Reverted(group_id=5, reverted_group_id=4, base_group_id=3, label=label, redo=True)
    redo_group, undo_group, original = ListOperations(capped()).execute().unwrap()[:3]
    assert (undo_group.label, undo_group.undoes_group_id, undo_group.undone_by) == (f"undo 3: {label}", 3, 5)
    assert (redo_group.label, redo_group.undoes_group_id, redo_group.undone_by) == (f"redo 3: {label}", 4, None)
    assert original.undone_by is None
    assert [(c.action, c.field, c.before, c.after) for c in undo_group.changes] == [("update", "amount", 250, 200)]


def test_naming_an_undo_group_redoes_it(capped: sessionmaker) -> None:
    _ok(capped, "undo")

    assert _ok(capped, "undo", "4") == "Redid group 3: set-cap Groceries 250 from 2026-01-01\n"
    assert _cap(capped) == "250.00"


def test_columns_a_check_ties_together_are_restored_in_one_write(capped: sessionmaker) -> None:
    # end-cap on the entry's own date clears amount and rule, which a CHECK
    # requires to be both set or both NULL.
    _ok(capped, "end-cap", "Groceries", "--from", "2026-01-01")

    _ok(capped, "undo")
    assert _cap(capped) == "250.00"
    _ok(capped, "redo")
    assert "no cap" in _ok(capped, "list-caps")


def test_a_replaced_state_is_restored(session_factory: sessionmaker) -> None:
    MoveState(session_factory()).execute(START, "BY").unwrap()
    MoveState(session_factory()).execute(START, "NW").unwrap()

    _ok(session_factory, "undo")

    assert "BY" in _ok(session_factory, "list-states")


def test_a_replaced_setting_is_restored(session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(settings.SETTINGS, "colour", Result.ok)
    _ok(session_factory, "set-setting", "colour", "red")
    _ok(session_factory, "set-setting", "colour", "blue")

    _ok(session_factory, "undo")

    assert "red" in _ok(session_factory, "list-settings")


def test_a_replaced_price_binding_is_restored(session_factory: sessionmaker) -> None:
    AddUnit(session_factory()).execute("X1", "Fictional fund", UnitKind.security).unwrap()
    for symbol in ("OLD", "NEW"):
        SetPriceSource(session_factory()).execute("X1", "file", symbol, ["file"]).unwrap()

    Undo(session_factory()).execute().unwrap()

    with session_factory() as session:
        assert session.query(PriceBinding.symbol).scalar() == "OLD"


def test_a_later_change_to_the_same_row_blocks_the_undo(capped: sessionmaker) -> None:
    _set_cap(capped, "300")

    assert _refused(capped, "undo", "3") == (
        "Error: Cannot undo group 3 (set-cap Groceries 250 from 2026-01-01): "
        "group 4 (set-cap Groceries 300 from 2026-01-01) changed the same rows later. Undo 4 first.\n"
    )


def test_every_blocking_group_is_named_newest_first(capped: sessionmaker) -> None:
    _set_cap(capped, "300")
    _set_cap(capped, "350")

    error = Undo(capped()).execute(3).unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert (error.reason, error.redo, error.group_id) == (BlockReason.later_change, False, 3)
    assert error.blockers == (
        Blocker(5, "set-cap Groceries 350 from 2026-01-01"),
        Blocker(4, "set-cap Groceries 300 from 2026-01-01"),
    )
    assert "Undo 5, then 4 first." in str(error)


def test_a_new_write_keeps_redo_but_the_redo_is_refused_if_it_touched_the_row(capped: sessionmaker) -> None:
    _ok(capped, "undo")
    _set_cap(capped, "300")

    assert _refused(capped, "redo") == (
        "Error: Cannot redo group 3 (set-cap Groceries 250 from 2026-01-01): "
        "group 5 (set-cap Groceries 300 from 2026-01-01) changed the same rows later. Undo 5 first.\n"
    )


def test_a_new_write_elsewhere_leaves_redo_available(capped: sessionmaker) -> None:
    _ok(capped, "undo")
    AddAccount(capped()).execute("Rent", AccountType.expense).unwrap()

    _ok(capped, "redo")

    assert _cap(capped) == "250.00"


def test_an_undone_later_change_does_not_block(capped: sessionmaker) -> None:
    _set_cap(capped, "300")
    _ok(capped, "undo")

    _ok(capped, "undo", "3")

    assert _cap(capped) == "200.00"


def test_redoing_an_older_write_is_blocked_by_the_undo_of_a_still_older_one(capped: sessionmaker) -> None:
    _set_cap(capped, "300")  # group 4, on top of group 3
    _ok(capped, "undo")  # 5 undoes 4
    _ok(capped, "undo")  # 6 undoes 3

    error = Undo(capped()).execute(5).unwrap_err()  # put 4 back over 6

    assert isinstance(error, UndoBlocked)
    assert error.redo
    assert [b.group_id for b in error.blockers] == [6]


def test_a_bare_undo_never_skips_to_an_older_group(capped: sessionmaker) -> None:
    _ok(capped, "add-account", "Rent")

    # The older cap changes could be undone, but the newest write cannot yet.
    assert _refused(capped, "undo") == "Error: Group 4 writes accounts, which undo does not cover yet\n"


def test_an_undone_group_cannot_be_undone_again(capped: sessionmaker) -> None:
    _ok(capped, "undo")

    assert _refused(capped, "undo", "3") == "Error: Group 3 is already undone by group 4; redo, or undo 4\n"


def test_an_unknown_group_is_refused(capped: sessionmaker) -> None:
    assert _refused(capped, "undo", "42") == "Error: No group 42\n"


def test_a_group_number_must_be_a_positive_integer(capped: sessionmaker) -> None:
    for group in ("0", "x"):
        assert _kohle(capped, "undo", group).exit_code == 2


def test_nothing_to_undo_or_redo(session_factory: sessionmaker) -> None:
    assert isinstance(Undo(session_factory()).execute().unwrap_err(), NothingToUndo)
    assert isinstance(Redo(session_factory()).execute().unwrap_err(), NothingToRedo)
    assert _refused(session_factory, "undo") == "Error: Nothing to undo\n"
    assert _refused(session_factory, "redo") == "Error: Nothing to redo\n"


def test_init_cannot_be_undone(write_init_toml, run_init) -> None:
    write_init_toml('state = "BW"\n')
    assert run_init().exit_code == 0

    result = CliRunner().invoke(cli, ["undo"])

    assert result.exit_code == 1
    assert result.output == "Error: Group 1 (init) cannot be undone\n"


def test_a_group_from_before_undo_cannot_be_undone(capped: sessionmaker) -> None:
    # What the migration leaves on a group recorded before this feature.
    with capped() as session:
        session.execute(update(OperationGroup).where(OperationGroup.id == 3).values(label=None, undoable=False))
        session.commit()

    assert _refused(capped, "undo") == (
        "Error: Group 3 was recorded before undo existed and cannot be undone\n"
    )


# --- Undoing created rows (issue 140) ---------------------------------------

TODAY = date(2026, 6, 15)

# One command per kind of row issue 140 lets undo remove. Each creates a row.
_COMMANDS: dict[str, list[str]] = {
    "set-cap": ["set-cap", "Groceries", "250", "day 1", "--from", "2026-03-01"],
    "end-cap": ["end-cap", "Groceries", "--from", "2026-05-01"],
    "move-state": ["move-state", "--from", "2026-03-01", "NW"],
    "set-sampling-rules": ["set-sampling-rules", "mid-month: day 4; salary: workday 4"],
    "set-setting": ["set-setting", "shape", "round"],
    "set-price-source": ["set-price-source", "X2", "file", "X2"],
    "fetch-prices": ["fetch-prices"],
}
# The rows of these have a unique key, which a redo can find taken.
_KEYED = sorted(set(_COMMANDS) - {"set-sampling-rules"})

_REPORTS: list[list[str]] = [
    ["list-caps"],
    ["budget", "--from", "2026-01-01"],
    ["list-states"],
    ["list-sampling-rules"],
    ["list-settings"],
    ["net-worth"],
    ["net-worth-history", "--from", "2026-01-01"],
    ["balance", "Depot"],
    ["positions"],
]


@pytest.fixture
def ledger(
    session_factory: sessionmaker,
    pin_today: Callable[[date], None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> sessionmaker:
    """Two held securities of which X1 has a price source, a cap, a start state
    and a close ready to be fetched."""
    pin_today(TODAY)
    prices = tmp_path / "prices.csv"
    prices.write_text("identifier,date,close\nX1,2026-06-12,130\nX2,2026-06-12,44\n")
    monkeypatch.setenv("KOHLE_PRICE_FILE", str(prices))
    for key in ("colour", "shape"):
        monkeypatch.setitem(settings.SETTINGS, key, Result.ok)
    with session_factory() as session:
        session.add(Account(name=PEOPLE_ROOT, type=AccountType.asset))
        session.commit()
    for args in (
        ["add-account", "Checking", "--type", "asset"],
        ["add-account", "Depot", "--type", "asset"],
        ["add-account", "Groceries"],
        ["add-unit", "X1", "Fictional fund", "--kind", "security"],
        ["add-unit", "X2", "Fictional bond", "--kind", "security"],
        ["move-state", "--from", "start", "BY"],
        ["record", "2026-01-10", "buy X1", "10", "--from", "Checking", "--to", "Depot",
         "--to-unit", "X1", "--to-price", "100"],
        ["record", "2026-02-10", "buy X2", "5", "--from", "Checking", "--to", "Depot",
         "--to-unit", "X2", "--to-price", "40"],
        ["record", "2026-03-05", "shop", "80", "--from", "Checking", "--to", "Groceries"],
        ["set-price-source", "X1", "file", "X1"],
        ["set-cap", "Groceries", "200", "day 1", "--from", "2026-01-01"],
        ["set-setting", "colour", "red"],
    ):
        _ok(session_factory, *args)
    return session_factory


def _reports(session_factory: sessionmaker) -> str:
    # No command shows the price bindings; what fetch-prices would ask does.
    targets = ListPriceTargets(session_factory()).execute().unwrap()
    return "".join(_ok(session_factory, *args) for args in _REPORTS) + repr((targets.by_plugin, targets.unbound))


def _newest_group(session_factory: sessionmaker) -> int:
    return ListOperations(session_factory()).execute().unwrap()[0].group_id


@pytest.mark.parametrize("name", sorted(_COMMANDS))
def test_undo_reads_as_if_the_command_never_ran_and_redo_puts_it_back(ledger: sessionmaker, name: str) -> None:
    before = _reports(ledger)
    _ok(ledger, *_COMMANDS[name])
    after = _reports(ledger)
    assert after != before

    _ok(ledger, "undo")
    assert _reports(ledger) == before

    _ok(ledger, "redo")
    assert _reports(ledger) == after


@pytest.mark.parametrize("name", sorted(_COMMANDS))
def test_an_undone_command_can_be_run_again(ledger: sessionmaker, name: str) -> None:
    first = _ok(ledger, *_COMMANDS[name])
    after = _reports(ledger)
    _ok(ledger, "undo")

    # The same close, state date, cap date, setting key and unit are free again.
    assert _ok(ledger, *_COMMANDS[name]) == first
    assert _reports(ledger) == after


@pytest.mark.parametrize("name", _KEYED)
def test_a_redo_over_a_new_row_with_the_same_key_is_refused(ledger: sessionmaker, name: str) -> None:
    _ok(ledger, *_COMMANDS[name])
    original = _newest_group(ledger)
    _ok(ledger, "undo")
    _ok(ledger, *_COMMANDS[name])
    again = _newest_group(ledger)

    message = _refused(ledger, "redo")

    assert message.startswith(f"Error: Cannot redo group {original} (")
    assert f": a row from group {again} (" in message
    assert message.endswith(f") holds the same unique key. Undo {again} first.\n")


def test_the_redo_goes_through_once_the_blocking_group_is_undone(ledger: sessionmaker) -> None:
    _ok(ledger, *_COMMANDS["move-state"])  # group n
    original = _newest_group(ledger)
    _ok(ledger, "undo")
    undo = _newest_group(ledger)
    _ok(ledger, "move-state", "--from", "2026-03-01", "HB")
    again = _newest_group(ledger)

    assert _refused(ledger, "redo") == (
        f"Error: Cannot redo group {original} (move-state 2026-03-01 NW): "
        f"a row from group {again} (move-state 2026-03-01 HB) holds the same unique key. Undo {again} first.\n"
    )

    _ok(ledger, "undo", str(again))
    # A bare redo would now bring the HB move back, so the first undo is named.
    _ok(ledger, "undo", str(undo))
    assert "2026-03-01  NW" in _ok(ledger, "list-states")


def test_a_refused_redo_names_every_blocker_newest_first(
    session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    for key in ("colour", "shape"):
        monkeypatch.setitem(settings.SETTINGS, key, Result.ok)
    settings.SetSettings(session_factory()).execute({"colour": "red", "shape": "round"}).unwrap()
    Undo(session_factory()).execute().unwrap()
    settings.SetSettings(session_factory()).execute({"colour": "blue"}).unwrap()
    settings.SetSettings(session_factory()).execute({"shape": "flat"}).unwrap()
    before = _snapshot(session_factory)

    error = Redo(session_factory()).execute().unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert error.blockers == (Blocker(4, "set-setting shape=flat"), Blocker(3, "set-setting colour=blue"))
    assert str(error).endswith(
        ": rows from groups 4 (set-setting shape=flat), 3 (set-setting colour=blue) "
        "hold the same unique keys. Undo 4, then 3 first."
    )
    assert _snapshot(session_factory) == before


def test_a_later_update_blocks_the_undo_of_the_creation(capped: sessionmaker) -> None:
    error = Undo(capped()).execute(2).unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert error.reason == BlockReason.later_change
    assert [b.group_id for b in error.blockers] == [3]


def test_a_row_no_group_recorded_is_named_by_table_and_id(session_factory: sessionmaker) -> None:
    MoveState(session_factory()).execute(START, "BY").unwrap()
    Undo(session_factory()).execute().unwrap()
    # As a row written before the trail existed: no operation names it.
    with session_factory() as session:
        session.add(StateEntry(effective_from=START, state="NW"))
        session.commit()

    error = Redo(session_factory()).execute().unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert error.reason == BlockReason.same_key
    assert error.blockers == (Blocker(None, None, RowRef("state_entries", 2)),)
    assert str(error) == (
        "Cannot redo group 1 (move-state start BY): state_entries 2 holds the same unique key."
    )


def test_redo_refuses_a_second_account_of_the_same_name(
    session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Undo does not cover accounts until issue 141, which widens the same gate.
    monkeypatch.setattr(operations, "_REVERTIBLE_TABLES", operations._REVERTIBLE_TABLES | {"accounts"})
    _ok(session_factory, "add-account", "Rent")
    _ok(session_factory, "undo")
    _ok(session_factory, "add-account", "Rent")

    assert _refused(session_factory, "redo") == (
        "Error: Cannot redo group 1 (add-account Rent): "
        "a row from group 3 (add-account Rent) holds the same unique key. Undo 3 first.\n"
    )


def test_a_reverted_creation_is_listed_as_deleted_and_restored(capped: sessionmaker) -> None:
    _ok(capped, "undo")
    _ok(capped, "undo", "2")
    _ok(capped, "redo")

    redo_group, undo_group = ListOperations(capped()).execute().unwrap()[:2]
    assert [(c.entity_type, c.action) for c in undo_group.changes] == [("cap_entries", "delete")]
    assert [(c.entity_type, c.action) for c in redo_group.changes] == [("cap_entries", "restore")]
    assert "cap_entries 1 restored" in _ok(capped, "list-operations")


def test_an_entry_is_soft_deleted_and_restored_with_its_lines(session: Session) -> None:
    def run(write: Callable[[DbTransactionContext], Result]) -> None:
        def use_case(ctx: DbTransactionContext) -> Result:
            ctx.label = "test"
            return write(ctx)

        DbTransaction(session).execute(use_case).unwrap()

    def deleted() -> list[bool]:
        entry = session.get(JournalEntry, 1, populate_existing=True)
        assert entry is not None
        lines = session.scalars(select(JournalLine).execution_options(populate_existing=True)).all()
        return [row.deleted_at is not None for row in (entry, *lines)]

    lines = [
        LineSpec(account_id=account, unit_id=1, quantity=Decimal(5), unit_price=Decimal(1), is_debit=debit)
        for account, debit in ((1, True), (2, False))
    ]
    run(lambda ctx: add_journal_entry_service(ctx, TODAY, "r1", "shop", lines))

    run(lambda ctx: soft_delete_row_service(ctx, "journal_entries", 1))
    assert deleted() == [True, True, True]
    run(lambda ctx: restore_row_service(ctx, "journal_entries", 1))
    assert deleted() == [False, False, False]


@pytest.mark.xfail(reason="scaffold: issue 141-144", strict=True)
def test_undo_placeholder() -> None:
    # TODO(issue 141-144): record 50.00, wrong-account import, buy/sell, add X then record; one test per command of 141, 143, 144; redoing from scratch; refusals (b), (c).
    raise NotImplementedError
