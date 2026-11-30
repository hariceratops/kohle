"""Undo and redo through the use cases and the CLI.

Issue 139-144. Design `dev/design/undo-delete-edit.md` §17.3.
So far only groups made of updates can be reverted (issue 139).
"""

import pytest
from click.testing import CliRunner
from click.testing import Result as CliResult
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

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
    OperationGroup,
    PriceBinding,
    UnitKind,
)
from kohle.use_cases import settings
from kohle.use_cases.accounts import PEOPLE_ROOT, AddAccount
from kohle.use_cases.bundesland import MoveState
from kohle.use_cases.operations import ListOperations, Redo, Reverted, Undo
from kohle.use_cases.prices import SetPriceSource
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
    _ok(capped, "undo")

    # Group 2 created the cap: refused, although nothing else is in its way.
    assert _refused(capped, "undo") == "Error: Group 2 writes cap_entries, which undo does not cover yet\n"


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


@pytest.mark.xfail(reason="scaffold: issue 140-144", strict=True)
def test_undo_placeholder() -> None:
    # TODO(issue 140-144): record 50.00, wrong-account import, buy/sell, add X then record; one test per command of 140, 141, 143, 144; redoing from scratch; refusals (b), (c), (d).
    raise NotImplementedError
