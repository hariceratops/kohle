"""Undo and redo through the use cases and the CLI.

Issue 139-144. Design `dev/design/undo-delete-edit.md` §17.3.
Undo reverts every group the ledger records, the corrections and `kohle-cli classification-rules run`
included (issue 144).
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
    CalendarEntry,
    CapEntry,
    Classification,
    JournalEntry,
    JournalLine,
    Operation,
    OperationGroup,
    PriceBinding,
    Split,
    UnitKind,
)
from kohle.domain.row_ref import RowRef
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import DbTransaction
from kohle.services.journal_services import LineSpec, add_journal_entry_service
from kohle.services.revert_services import (
    restore_row_service,
    set_columns_service,
    soft_delete_row_service,
)
from kohle.use_cases import settings
from kohle.use_cases.accounts import PEOPLE_ROOT, AddAccount
from kohle.use_cases.operations import ListOperations, Redo, Reverted, Undo
from kohle.use_cases.prices import ListPriceTargets, SetPriceSource
from kohle.use_cases.units import AddUnit
from kohle.use_cases.workday_calendar import SetWorkdayCalendar
from tests.calendar_helpers import CALENDARS


def _kohle(session_factory: sessionmaker, *args: str) -> CliResult:
    return CliRunner().invoke(cli, list(args), obj=session_factory)


def _ok(session_factory: sessionmaker, *args: str) -> str:
    result = _kohle(session_factory, *args)
    assert result.exit_code == 0, result.output
    return result.output


def _set_cap(session_factory: sessionmaker, amount: str) -> None:
    _ok(session_factory, "spending-cap", "set", "Groceries", amount, "day 1", "--from", "2026-01-01")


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
    return _ok(session_factory, "spending-cap", "list").splitlines()[2].split()[2]


@pytest.fixture
def capped(session_factory: sessionmaker) -> sessionmaker:
    """Group 1 adds Groceries, group 2 creates its cap of 200, group 3 raises it
    to 250."""
    _add_people(session_factory)
    _ok(session_factory, "account", "add", "Groceries")
    _set_cap(session_factory, "200")
    _set_cap(session_factory, "250")
    return session_factory


def test_undo_restores_the_cap_and_redo_puts_the_raise_back(capped: sessionmaker) -> None:
    assert _ok(capped, "undo") == "Undid group 3: spending-cap set Groceries 250 from 2026-01-01\n"
    assert _cap(capped) == "200.00"

    assert _ok(capped, "redo") == "Redid group 3: spending-cap set Groceries 250 from 2026-01-01\n"
    assert _cap(capped) == "250.00"

    # The redone write is live again, so a bare undo takes it once more.
    assert _ok(capped, "undo") == "Undid group 3: spending-cap set Groceries 250 from 2026-01-01\n"
    assert _cap(capped) == "200.00"


def test_each_revert_is_one_group_linked_to_what_it_reverted(capped: sessionmaker) -> None:
    undone = Undo(capped()).execute(3).unwrap()
    redone = Redo(capped()).execute().unwrap()

    label = "spending-cap set Groceries 250 from 2026-01-01"
    assert undone == Reverted(group_id=4, reverted_group_id=3, base_group_id=3, label=label, redo=False)
    assert redone == Reverted(group_id=5, reverted_group_id=4, base_group_id=3, label=label, redo=True)
    redo_group, undo_group, original = ListOperations(capped()).execute().unwrap()[:3]
    assert (undo_group.label, undo_group.undoes_group_id, undo_group.undone_by) == (f"undo 3: {label}", 3, 5)
    assert (redo_group.label, redo_group.undoes_group_id, redo_group.undone_by) == (f"redo 3: {label}", 4, None)
    assert original.undone_by is None
    assert [(c.action, c.field, c.before, c.after) for c in undo_group.changes] == [("update", "amount", 250, 200)]


def test_naming_an_undo_group_redoes_it(capped: sessionmaker) -> None:
    _ok(capped, "undo")

    assert _ok(capped, "undo", "4") == "Redid group 3: spending-cap set Groceries 250 from 2026-01-01\n"
    assert _cap(capped) == "250.00"


def test_columns_a_check_ties_together_are_restored_in_one_write(capped: sessionmaker) -> None:
    # spending-cap end on the entry's own date clears amount and rule, which a CHECK
    # requires to be both set or both NULL.
    _ok(capped, "spending-cap", "end", "Groceries", "--from", "2026-01-01")

    _ok(capped, "undo")
    assert _cap(capped) == "250.00"
    _ok(capped, "redo")
    assert "no cap" in _ok(capped, "spending-cap", "list")


def test_a_replaced_state_is_restored(session_factory: sessionmaker) -> None:
    SetWorkdayCalendar(session_factory()).execute(START, "DE-BY", calendars=CALENDARS).unwrap()
    SetWorkdayCalendar(session_factory()).execute(START, "DE-NW", calendars=CALENDARS).unwrap()

    _ok(session_factory, "undo")

    assert "DE-BY" in _ok(session_factory, "workday-calendar", "list")


def test_a_replaced_setting_is_restored(session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(settings.SETTINGS, "colour", Result.ok)
    _ok(session_factory, "setting", "set", "colour", "red")
    _ok(session_factory, "setting", "set", "colour", "blue")

    _ok(session_factory, "undo")

    assert "red" in _ok(session_factory, "setting", "list")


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
        "Error: Cannot undo group 3 (spending-cap set Groceries 250 from 2026-01-01): "
        "group 4 (spending-cap set Groceries 300 from 2026-01-01) changed the same rows later. Undo 4 first.\n"
    )


def test_every_blocking_group_is_named_newest_first(capped: sessionmaker) -> None:
    _set_cap(capped, "300")
    _set_cap(capped, "350")

    error = Undo(capped()).execute(3).unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert (error.reason, error.redo, error.group_id) == (BlockReason.later_change, False, 3)
    assert error.blockers == (
        Blocker(5, "spending-cap set Groceries 350 from 2026-01-01"),
        Blocker(4, "spending-cap set Groceries 300 from 2026-01-01"),
    )
    assert "Undo 5, then 4 first." in str(error)


def test_a_new_write_keeps_redo_but_the_redo_is_refused_if_it_touched_the_row(capped: sessionmaker) -> None:
    _ok(capped, "undo")
    _set_cap(capped, "300")

    assert _refused(capped, "redo") == (
        "Error: Cannot redo group 3 (spending-cap set Groceries 250 from 2026-01-01): "
        "group 5 (spending-cap set Groceries 300 from 2026-01-01) changed the same rows later. Undo 5 first.\n"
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
    _ok(capped, "account", "add", "Rent")
    _ok(capped, "record", "2026-03-05", "shop", "10", "--from", "Rent", "--to", "Groceries")
    with capped() as session:
        session.execute(update(OperationGroup).where(OperationGroup.id == 5).values(undoable=False))
        session.commit()

    # The older cap changes could be undone, but the newest write cannot.
    assert _refused(capped, "undo") == "Error: Group 5 (record 2026-03-05 shop 10) cannot be undone\n"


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
    write_init_toml('workday-calendar = "DE-BW"\n')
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
    "spending-cap set": ["spending-cap", "set", "Groceries", "250", "day 1", "--from", "2026-03-01"],
    "spending-cap end": ["spending-cap", "end", "Groceries", "--from", "2026-05-01"],
    "workday-calendar set": ["workday-calendar", "set", "--from", "2026-03-01", "DE-NW"],
    "net-worth-sampling set": ["net-worth-sampling", "set", "mid-month: day 4; mid-month: workday 4"],
    "setting set": ["setting", "set", "shape", "round"],
    "price set-source": ["price", "set-source", "X2", "file", "X2"],
    "price fetch": ["price", "fetch"],
}
# The rows of these have a unique key, which a redo can find taken.
_KEYED = sorted(set(_COMMANDS) - {"net-worth-sampling set"})

_REPORTS: list[list[str]] = [
    ["spending-cap", "list"],
    ["report", "budget", "--from", "2026-01-01"],
    ["workday-calendar", "list"],
    ["net-worth-sampling", "list"],
    ["setting", "list"],
    ["report", "net-worth"],
    ["report", "net-worth-history", "--from", "2026-01-01"],
    ["report", "balance", "Depot"],
    ["report", "open-positions"],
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
        ["account", "add", "Checking", "--type", "asset"],
        ["account", "add", "Depot", "--type", "asset"],
        ["account", "add", "Groceries"],
        ["unit", "add", "X1", "Fictional fund", "--kind", "security"],
        ["unit", "add", "X2", "Fictional bond", "--kind", "security"],
        ["workday-calendar", "set", "--from", "start", "DE-BY"],
        ["record", "2026-01-10", "buy X1", "10", "--from", "Checking", "--to", "Depot",
         "--to-unit", "X1", "--to-price", "100"],
        ["record", "2026-02-10", "buy X2", "5", "--from", "Checking", "--to", "Depot",
         "--to-unit", "X2", "--to-price", "40"],
        ["record", "2026-03-05", "shop", "80", "--from", "Checking", "--to", "Groceries"],
        ["price", "set-source", "X1", "file", "X1"],
        ["spending-cap", "set", "Groceries", "200", "day 1", "--from", "2026-01-01"],
        ["setting", "set", "colour", "red"],
    ):
        _ok(session_factory, *args)
    return session_factory


def _reports(session_factory: sessionmaker) -> str:
    # No command shows the price bindings; what price fetch would ask does.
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
    _ok(ledger, *_COMMANDS["workday-calendar set"])  # group n
    original = _newest_group(ledger)
    _ok(ledger, "undo")
    undo = _newest_group(ledger)
    _ok(ledger, "workday-calendar", "set", "--from", "2026-03-01", "DE-HB")
    again = _newest_group(ledger)

    assert _refused(ledger, "redo") == (
        f"Error: Cannot redo group {original} (workday-calendar set 2026-03-01 DE-NW): "
        f"a row from group {again} (workday-calendar set 2026-03-01 DE-HB) holds the same unique key. Undo {again} first.\n"
    )

    _ok(ledger, "undo", str(again))
    # A bare redo would now bring the HB move back, so the first undo is named.
    _ok(ledger, "undo", str(undo))
    assert "2026-03-01  DE-NW" in _ok(ledger, "workday-calendar", "list")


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
    assert error.blockers == (Blocker(4, "setting set shape=flat"), Blocker(3, "setting set colour=blue"))
    assert str(error).endswith(
        ": rows from groups 4 (setting set shape=flat), 3 (setting set colour=blue) "
        "hold the same unique keys. Undo 4, then 3 first."
    )
    assert _snapshot(session_factory) == before


def test_a_later_update_blocks_the_undo_of_the_creation(capped: sessionmaker) -> None:
    error = Undo(capped()).execute(2).unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert error.reason == BlockReason.later_change
    assert [b.group_id for b in error.blockers] == [3]


def test_a_row_no_group_recorded_is_named_by_table_and_id(session_factory: sessionmaker) -> None:
    SetWorkdayCalendar(session_factory()).execute(START, "DE-BY", calendars=CALENDARS).unwrap()
    Undo(session_factory()).execute().unwrap()
    # As a row written before the trail existed: no operation names it.
    with session_factory() as session:
        session.add(CalendarEntry(effective_from=START, code="DE-NW"))
        session.commit()

    error = Redo(session_factory()).execute().unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert error.reason == BlockReason.same_key
    assert error.blockers == (Blocker(None, None, RowRef("calendar_entries", 2)),)
    assert str(error) == (
        "Cannot redo group 1 (workday-calendar set start DE-BY): calendar_entries 2 holds the same unique key."
    )


def test_redo_refuses_a_second_account_of_the_same_name(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "Rent")
    _ok(session_factory, "undo")
    _ok(session_factory, "account", "add", "Rent")

    assert _refused(session_factory, "redo") == (
        "Error: Cannot redo group 1 (account add Rent): "
        "a row from group 3 (account add Rent) holds the same unique key. Undo 3 first.\n"
    )


def test_a_reverted_creation_is_listed_as_deleted_and_restored(capped: sessionmaker) -> None:
    _ok(capped, "undo")
    _ok(capped, "undo", "2")
    _ok(capped, "redo")

    redo_group, undo_group = ListOperations(capped()).execute().unwrap()[:2]
    assert [(c.entity_type, c.action) for c in undo_group.changes] == [("cap_entries", "delete")]
    assert [(c.entity_type, c.action) for c in redo_group.changes] == [("cap_entries", "restore")]
    assert "cap_entries 1 restored" in _ok(capped, "history")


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


# --- Undoing accounts, units, split groups and rules (issue 141) -----------

_RULE = '[[rule]]\naccount = "Groceries"\n[rule.when]\nany_field = "REWE"\n'


def _add_people(session_factory: sessionmaker) -> None:
    # The migration seeds People without a group, and spending-cap set needs it.
    with session_factory() as session:
        session.add(Account(name=PEOPLE_ROOT, type=AccountType.asset))
        session.commit()


def _rules(session_factory: sessionmaker) -> str:
    return _ok(session_factory, "classification-rules", "show").split("\n", 1)[1]


def _apply_rules(session_factory: sessionmaker, tmp_path: Path, text: str) -> str:
    path = tmp_path / "rules.toml"
    path.write_text(text)
    return _ok(session_factory, "classification-rules", "load", str(path), "--yes")


def test_a_mistyped_account_is_undone_and_added_again(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "Chekcing", "--type", "asset", "--iban", "DE89370400440532013000")

    assert _ok(session_factory, "undo") == "Undid group 1: account add Chekcing\n"
    assert "Chekcing" not in _ok(session_factory, "account", "list")

    # The name and the IBAN are free again, and the new row is a new account.
    assert _ok(session_factory, "account", "add", "Checking", "--type", "asset", "--iban", "DE89370400440532013000") == (
        "Added account Checking (asset) with id 2\n"
    )


def test_an_undone_account_comes_back_with_its_id_on_redo(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "Rent")
    before = _ok(session_factory, "account", "list")
    _ok(session_factory, "undo")

    assert _ok(session_factory, "redo") == "Redid group 1: account add Rent\n"

    assert _ok(session_factory, "account", "list") == before


def test_an_account_name_is_unique_among_live_accounts_only(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "Rent")
    _ok(session_factory, "undo")
    _ok(session_factory, "account", "add", "Rent")

    assert _kohle(session_factory, "account", "add", "Rent").output == "Error: Account Rent already exists\n"


def test_undoing_the_creation_of_a_child_leaves_its_parent(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "Cash", "--type", "asset")
    _ok(session_factory, "account", "add", "Rent", "--type", "asset", "--parent", "Cash")

    _ok(session_factory, "undo")

    listed = _ok(session_factory, "account", "list")
    assert "Cash" in listed
    assert "Rent" not in listed


def test_a_parent_with_a_live_child_cannot_be_undone(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "Cash", "--type", "asset")
    _ok(session_factory, "account", "add", "Rent", "--type", "asset", "--parent", "Cash")

    assert _refused(session_factory, "undo", "1") == (
        "Error: Cannot undo group 1 (account add Cash): "
        "what it created is still used by group 2 (account add Rent). Undo 2 first.\n"
    )


def test_an_added_unit_is_undone_and_redone(session_factory: sessionmaker) -> None:
    _ok(session_factory, "unit", "add", "X1", "Fictional fund")
    listed = _ok(session_factory, "unit", "list")

    assert _ok(session_factory, "undo") == "Undid group 1: unit add X1\n"
    assert _ok(session_factory, "unit", "list") == ""

    assert _ok(session_factory, "redo") == "Redid group 1: unit add X1\n"
    assert _ok(session_factory, "unit", "list") == listed


def test_an_undone_unit_is_added_again_as_a_new_row(session_factory: sessionmaker) -> None:
    _ok(session_factory, "unit", "add", "X1", "Fictional fund")
    _ok(session_factory, "undo")

    assert _ok(session_factory, "unit", "add", "X1", "Fictional fund") == "Added unit X1 (security) with id 2\n"


def test_an_added_split_group_is_undone_added_again_and_redone(session_factory: sessionmaker) -> None:
    _ok(session_factory, "split-group", "add", "Trip")

    assert _ok(session_factory, "undo") == "Undid group 1: split-group add Trip\n"
    # The name is free again while the group is undone, and taken once it is back.
    _ok(session_factory, "split-group", "add", "Trip")
    _ok(session_factory, "undo")

    assert _ok(session_factory, "redo") == "Redid group 3: split-group add Trip\n"
    assert _kohle(session_factory, "split-group", "add", "Trip").exit_code == 1


def test_an_added_rule_is_undone_and_redone(session_factory: sessionmaker, tmp_path: Path) -> None:
    _ok(session_factory, "account", "add", "Groceries")
    rules = _rules(session_factory)
    _apply_rules(session_factory, tmp_path, rules + _RULE)
    with_rule = _rules(session_factory)
    assert with_rule != rules

    assert _ok(session_factory, "undo").startswith("Undid group 2: classification-rules load")
    assert _rules(session_factory) == rules

    _ok(session_factory, "redo")
    assert _rules(session_factory) == with_rule


def test_a_retired_rule_is_restored_by_undo_and_retired_again_by_redo(
    session_factory: sessionmaker, tmp_path: Path
) -> None:
    _ok(session_factory, "account", "add", "Groceries")
    _apply_rules(session_factory, tmp_path, _rules(session_factory) + _RULE)
    with_rule = _rules(session_factory)
    _apply_rules(session_factory, tmp_path, "")
    assert _rules(session_factory) != with_rule

    _ok(session_factory, "undo")
    assert _rules(session_factory) == with_rule

    _ok(session_factory, "redo")
    assert _rules(session_factory) != with_rule


def test_edit_rules_is_undone_like_apply_rules(
    session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ok(session_factory, "account", "add", "Groceries")
    rules = _rules(session_factory)
    monkeypatch.setenv("EDITOR", "ed")
    monkeypatch.setattr("click.edit", lambda text=None, **kwargs: text + _RULE)
    assert CliRunner().invoke(cli, ["classification-rules", "edit"], obj=session_factory, input="y\n").exit_code == 0
    assert _rules(session_factory) != rules

    _ok(session_factory, "undo")

    assert _rules(session_factory) == rules


def test_an_account_with_a_live_cap_cannot_be_undone(capped: sessionmaker) -> None:
    assert _refused(capped, "undo", "1") == (
        "Error: Cannot undo group 1 (account add Groceries): "
        "what it created is still used by group 2 (spending-cap set Groceries 200 from 2026-01-01). Undo 2 first.\n"
    )


def test_an_account_is_undone_once_the_caps_on_it_are_undone(capped: sessionmaker) -> None:
    for _ in range(3):
        _ok(capped, "undo")

    # Neither the cap row nor its updates are live any longer.
    assert "Groceries" not in _ok(capped, "account", "list")


def test_an_account_with_postings_cannot_be_undone(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "account", "add", "Cash", "--type", "asset")
    _ok(session_factory, "record", "2026-03-05", "Top up", "50", "--from", "Checking", "--to", "Cash")

    assert _refused(session_factory, "undo", "2") == (
        "Error: Cannot undo group 2 (account add Cash): "
        "what it created is still used by group 3 (record 2026-03-05 Top up 50). Undo 3 first.\n"
    )


def test_a_unit_with_a_price_source_cannot_be_undone(session_factory: sessionmaker) -> None:
    _ok(session_factory, "unit", "add", "X1", "Fictional fund")
    _ok(session_factory, "price", "set-source", "X1", "file", "X1")

    assert _refused(session_factory, "undo", "1") == (
        "Error: Cannot undo group 1 (unit add X1): "
        "what it created is still used by group 2 (price set-source X1 file X1). Undo 2 first.\n"
    )


def test_a_split_group_with_a_split_cannot_be_undone(session_factory: sessionmaker) -> None:
    _ok(session_factory, "split-group", "add", "Trip")
    with session_factory() as session:
        session.add(JournalEntry(id=1, entry_date=TODAY, reference="r1"))
        session.add(Split(journal_entry_id=1, group_id=1))
        session.commit()

    # No group recorded the split, so it is named by table and id.
    assert _refused(session_factory, "undo") == (
        "Error: Cannot undo group 1 (split-group add Trip): what it created is still used by splits 1.\n"
    )


def test_a_rule_that_a_classification_names_cannot_be_undone(session_factory: sessionmaker, tmp_path: Path) -> None:
    _ok(session_factory, "account", "add", "Groceries")
    _apply_rules(session_factory, tmp_path, _rules(session_factory) + _RULE)
    with session_factory() as session:
        session.add(JournalEntry(id=1, entry_date=TODAY, reference="r1"))
        session.add(
            Classification(journal_entry_id=1, proposed_account_id=1, final_account_id=1, matched_rule_id=1)
        )
        session.commit()

    message = _refused(session_factory, "undo")

    assert message.endswith("what it created is still used by classifications 1.\n")


def test_a_refusal_names_the_newest_group_that_set_the_column(session_factory: sessionmaker) -> None:
    _add_people(session_factory)
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "account", "add", "Cash", "--type", "asset")
    _ok(session_factory, "account", "add", "Rent")
    _ok(session_factory, "spending-cap", "set", "Rent", "100", "day 1", "--from", "2026-01-01")
    _ok(session_factory, "account", "add", "Savings")
    # A cap that group 5 moved onto Cash (id 3; People is id 1).
    with session_factory() as session:
        session.execute(update(CapEntry).values(account_id=3))
        session.add(Operation(group_id=5, entity_type="cap_entries", entity_id=1, action="update",
                              field="account_id", state="4", after_state="3"))
        session.commit()

    error = Undo(session_factory()).execute(2).unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert error.reason == BlockReason.referenced
    assert error.blockers == (Blocker(5, "account add Savings"),)


def test_a_redo_is_refused_when_what_it_restores_uses_an_undone_account(session_factory: sessionmaker) -> None:
    _add_people(session_factory)
    _ok(session_factory, "account", "add", "Rent")
    _ok(session_factory, "spending-cap", "set", "Rent", "100", "day 1", "--from", "2026-01-01")
    _ok(session_factory, "undo")  # 3 undoes the cap
    _ok(session_factory, "undo")  # 4 undoes the account

    assert _refused(session_factory, "undo", "3") == (
        "Error: Cannot redo group 2 (spending-cap set Rent 100 from 2026-01-01): "
        "it would use what group 4 (undo 1: account add Rent) undid. Undo 4 first.\n"
    )

    # Undoing the undo of the account redoes it, and then the cap can come back.
    _ok(session_factory, "undo", "4")
    _ok(session_factory, "undo", "3")
    assert "Rent" in _ok(session_factory, "spending-cap", "list")


def test_undoing_a_retirement_is_refused_when_the_rules_account_was_undone(
    session_factory: sessionmaker, tmp_path: Path
) -> None:
    # Direction two of refusal (b): the retired rule names Groceries, whose
    # creation is undone while the rule is not live, which undo allows.
    _ok(session_factory, "account", "add", "Groceries")
    _apply_rules(session_factory, tmp_path, _rules(session_factory) + _RULE)
    _apply_rules(session_factory, tmp_path, "")
    _ok(session_factory, "undo", "3")  # restores the rule
    _ok(session_factory, "undo", "2")  # removes it again, as created
    _ok(session_factory, "undo", "1")  # the account is no longer used

    error = Undo(session_factory()).execute(5).unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert error.reason == BlockReason.uses_undone
    assert error.redo
    assert error.blockers == (Blocker(6, "undo 1: account add Groceries"),)


def test_redoing_a_retirement_is_not_refused_for_what_still_names_the_rule(
    session_factory: sessionmaker, tmp_path: Path
) -> None:
    _ok(session_factory, "account", "add", "Groceries")
    _apply_rules(session_factory, tmp_path, _rules(session_factory) + _RULE)
    _apply_rules(session_factory, tmp_path, "")
    _ok(session_factory, "undo")
    with session_factory() as session:
        session.add(JournalEntry(id=1, entry_date=TODAY, reference="r1"))
        session.add(
            Classification(journal_entry_id=1, proposed_account_id=1, final_account_id=1, matched_rule_id=1)
        )
        session.commit()

    # A command retires a rule that classifications name, so redoing it may.
    assert _ok(session_factory, "redo").startswith("Redid group 3: classification-rules load")


# --- Undoing hand-recorded entries (issue 142) ------------------------------

_SPLIT = ["record-split", "2026-03-08", "Shared dinner", "--line", "Checking:120:EUR:1:credit",
          "--line", "Alice:60:EUR:1:debit", "--line", "Groceries:60:EUR:1:debit"]


def _entries_ledger(session_factory: sessionmaker) -> sessionmaker:
    """Checking, Groceries and Alice, with one earlier entry so that EUR exists."""
    _add_people(session_factory)
    with session_factory() as session:
        session.add(CalendarEntry(effective_from=START, code="DE-BY"))
        session.commit()
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "account", "add", "Groceries", "--type", "asset")
    _ok(session_factory, "account", "add", "Alice", "--type", "asset")
    _ok(session_factory, "record", "2026-03-01", "Salary", "1000", "--from", "Alice", "--to", "Checking")
    return session_factory


def _entry_reports(session_factory: sessionmaker) -> list[str]:
    return [
        _ok(session_factory, *argv)
        for argv in (
            ["report", "balance", "Checking"],
            ["report", "balance", "Groceries"],
            ["report", "net-worth"],
            ["report", "net-worth-history", "--from", "2026-01-01"],
            ["ledger-entries", "list", "Checking", "--from", "2026-01-01", "--to", "2026-12-31"],
            ["ledger-entries", "list", "Groceries", "--from", "2026-01-01", "--to", "2026-12-31"],
        )
    ]


@pytest.fixture
def entries(session_factory: sessionmaker, pin_today: Callable[[date], None]) -> sessionmaker:
    pin_today(TODAY)
    return _entries_ledger(session_factory)


def test_an_undone_entry_is_in_no_report(entries: sessionmaker) -> None:
    before = _entry_reports(entries)

    _ok(entries, "record", "2026-03-05", "Corner shop", "50.00", "--from", "Checking", "--to", "Groceries")
    assert _entry_reports(entries) != before

    assert _ok(entries, "undo") == "Undid group 5: record 2026-03-05 Corner shop 50\n"

    after = _entry_reports(entries)
    assert after == before
    assert "Corner shop" not in after[4] + after[5]


def test_a_redone_entry_comes_back_with_its_lines(entries: sessionmaker) -> None:
    _ok(entries, "record", "2026-03-05", "Corner shop", "50.00", "--from", "Checking", "--to", "Groceries")
    recorded = _entry_reports(entries)
    _ok(entries, "undo")

    assert _ok(entries, "redo") == "Redid group 5: record 2026-03-05 Corner shop 50\n"

    assert _entry_reports(entries) == recorded


def test_an_undone_entry_is_soft_deleted_with_its_lines(entries: sessionmaker) -> None:
    _ok(entries, "record", "2026-03-05", "Corner shop", "50.00", "--from", "Checking", "--to", "Groceries")
    _ok(entries, "undo")

    with entries() as session:
        entry = session.scalars(select(JournalEntry).where(JournalEntry.description == "Corner shop")).one()
        lines = session.scalars(select(JournalLine).where(JournalLine.entry_id == entry.id)).all()

    assert entry.deleted_at is not None
    assert len(lines) == 2
    assert all(line.deleted_at is not None for line in lines)


def test_a_split_entry_is_undone_and_redone_like_any_entry(entries: sessionmaker) -> None:
    before = _entry_reports(entries)
    _ok(entries, *_SPLIT)
    recorded = _entry_reports(entries)
    assert recorded != before

    assert _ok(entries, "undo") == "Undid group 5: record-split 2026-03-08 Shared dinner (3 lines)\n"
    assert _entry_reports(entries) == before
    assert "Alice" in _ok(entries, "account", "list")

    _ok(entries, "redo")
    assert _entry_reports(entries) == recorded


def test_the_same_entry_can_be_recorded_again_after_an_undo(entries: sessionmaker) -> None:
    _ok(entries, "record", "2026-03-05", "Corner shop", "50.00", "--from", "Checking", "--to", "Groceries")
    recorded = _entry_reports(entries)
    _ok(entries, "undo")

    _ok(entries, "record", "2026-03-05", "Corner shop", "50.00", "--from", "Checking", "--to", "Groceries")

    # The entry is a new row, so its id differs from the first one's.
    again = _entry_reports(entries)
    assert again[:4] == recorded[:4]
    assert "Corner shop" in again[4]


def test_the_undo_of_an_entry_lists_what_it_removed(entries: sessionmaker) -> None:
    _ok(entries, "record", "2026-03-05", "Corner shop", "50.00", "--from", "Checking", "--to", "Groceries")
    _ok(entries, "undo")

    changes = [line.split()[-3:] for line in _ok(entries, "history").splitlines()[2:3]]

    assert changes == [["journal_entries", "2", "deleted"]]


def _broker(session_factory: sessionmaker) -> sessionmaker:
    """Groups 1-5: accounts, a unit and an opening deposit, so that the buy is
    not the group that created EUR."""
    _add_people(session_factory)
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "account", "add", "Depot", "--type", "asset")
    _ok(session_factory, "account", "add", "Salary", "--type", "income")
    _ok(session_factory, "unit", "add", "X1", "Fictional fund", "--kind", "security")
    _ok(session_factory, "record", "2026-01-01", "Opening", "5000", "--from", "Salary", "--to", "Checking")
    return session_factory


def _buy(session_factory: sessionmaker, day: str = "2026-01-10", quantity: str = "10", price: str = "100") -> None:
    _ok(session_factory, "record", day, "buy X1", quantity, "--from", "Checking", "--to", "Depot",
        "--to-unit", "X1", "--to-price", price)


def _sell(session_factory: sessionmaker, quantity: str = "10") -> None:
    _ok(session_factory, "record", "2026-04-01", "sell X1", quantity, "--from", "Depot", "--to", "Checking",
        "--from-unit", "X1", "--from-price", "110")


def test_a_buy_cannot_be_undone_while_a_sale_depends_on_its_lots(session_factory: sessionmaker) -> None:
    _broker(session_factory)
    _buy(session_factory)  # 6
    _sell(session_factory)  # 7

    message = _refused(session_factory, "undo", "6")

    assert message.startswith(
        "Error: Cannot undo group 6 (record 2026-01-10 buy X1 10): without it, "
        "group 7 (record 2026-04-01 sell X1 10) would fail: X1 in 'Depot' on 2026-04-01: "
        "disposes of 10 more than the account holds"
    )
    assert message.endswith("? Undo 7 first.\n")


def test_a_refused_buy_undo_names_the_sale_as_the_blocker(session_factory: sessionmaker) -> None:
    _broker(session_factory)
    _buy(session_factory)
    _sell(session_factory)

    error = Undo(session_factory()).execute(6).unwrap_err()

    assert isinstance(error, UndoBlocked)
    assert error.reason == BlockReason.lots
    assert error.blockers == (Blocker(7, "record 2026-04-01 sell X1 10"),)


def test_the_buy_is_undone_once_the_sale_is(session_factory: sessionmaker) -> None:
    _broker(session_factory)
    _buy(session_factory)
    _sell(session_factory)

    _ok(session_factory, "undo", "7")

    assert _ok(session_factory, "undo", "6") == "Undid group 6: record 2026-01-10 buy X1 10\n"
    assert "No positions" in _ok(session_factory, "report", "open-positions")


def test_a_buy_with_a_sale_of_part_of_it_cannot_be_undone(session_factory: sessionmaker) -> None:
    _broker(session_factory)
    _buy(session_factory)
    _sell(session_factory, "4")

    assert "group 7" in _refused(session_factory, "undo", "6")


def test_a_second_buy_covers_the_sale_so_the_first_can_be_undone(session_factory: sessionmaker) -> None:
    _broker(session_factory)
    _buy(session_factory)
    _sell(session_factory)
    _buy(session_factory, "2026-02-10", price="90")

    assert _ok(session_factory, "undo", "6").startswith("Undid group 6")


def test_a_redo_that_would_oversell_names_no_other_group(session_factory: sessionmaker) -> None:
    _broker(session_factory)
    _buy(session_factory)  # 6
    _sell(session_factory)  # 7
    _ok(session_factory, "undo", "7")  # 8
    _ok(session_factory, "undo", "6")  # 9, the buy and then its lots are gone

    message = _refused(session_factory, "undo", "8")  # puts the sale back

    assert message.startswith(
        "Error: Cannot redo group 7 (record 2026-04-01 sell X1 10): with it, the replay of the lots would fail: "
        "X1 in 'Depot' on 2026-04-01: disposes of 10 more than the account holds"
    )
    assert "first" not in message


def test_a_revert_that_the_replay_refuses_leaves_the_ledger_as_it_was(session_factory: sessionmaker) -> None:
    _broker(session_factory)
    _buy(session_factory)
    _sell(session_factory)
    before = _snapshot(session_factory)

    assert Undo(session_factory()).execute(6).is_err

    assert _snapshot(session_factory) == before


def test_a_revert_that_touches_no_entry_is_not_checked_against_the_lots(session_factory: sessionmaker) -> None:
    _add_people(session_factory)
    _ok(session_factory, "account", "add", "Depot", "--type", "asset")
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "unit", "add", "X1", "Fictional fund", "--kind", "security")
    _ok(session_factory, "account", "add", "Rent")
    _ok(session_factory, "spending-cap", "set", "Rent", "100", "day 1", "--from", "2026-01-01")
    with session_factory() as session:
        # A sale of units nobody bought: the replay already fails.
        entry = JournalEntry(entry_date=TODAY, reference="sale")
        entry.lines = [
            JournalLine(account_id=3, unit_id=1, quantity=Decimal(1), unit_price=Decimal(1), is_debit=False),
        ]
        session.add(entry)
        session.commit()

    assert _ok(session_factory, "undo").startswith("Undid group 5: spending-cap set Rent")


def test_a_redo_is_refused_when_the_entry_uses_an_undone_account(session_factory: sessionmaker) -> None:
    _add_people(session_factory)
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "account", "add", "Groceries", "--type", "asset")
    _ok(session_factory, "record", "2026-03-05", "Corner shop", "50", "--from", "Checking", "--to", "Groceries")
    _ok(session_factory, "undo")  # 4 undoes the entry
    _ok(session_factory, "undo")  # 5 undoes Groceries

    message = _refused(session_factory, "undo", "4")

    assert message == (
        "Error: Cannot redo group 3 (record 2026-03-05 Corner shop 50): "
        "it would use what group 5 (undo 2: account add Groceries) undid. Undo 5 first.\n"
    )


def test_an_account_cannot_be_undone_while_an_entry_posts_to_it(session_factory: sessionmaker) -> None:
    _add_people(session_factory)
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "account", "add", "Groceries", "--type", "asset")
    _ok(session_factory, "record", "2026-03-05", "Corner shop", "50", "--from", "Checking", "--to", "Groceries")

    assert "still used by group 3 (record 2026-03-05 Corner shop 50)" in _refused(session_factory, "undo", "2")

    _ok(session_factory, "undo", "3")
    assert _ok(session_factory, "undo", "2") == "Undid group 2: account add Groceries\n"


def test_the_first_entry_cannot_be_undone_while_a_later_one_uses_euro(entries: sessionmaker) -> None:
    # Group 4 created the EUR unit that the later entry's lines name.
    _ok(entries, "record", "2026-03-05", "Corner shop", "50", "--from", "Checking", "--to", "Groceries")

    assert _refused(entries, "undo", "4") == (
        "Error: Cannot undo group 4 (record 2026-03-01 Salary 1000): "
        "what it created is still used by group 5 (record 2026-03-05 Corner shop 50). Undo 5 first.\n"
    )


# --- Undoing an import (issue 143) -------------------------------------------

FIXTURES = Path(__file__).parent / "fixtures"
_CHECKING_APRIL = str(FIXTURES / "transfer_checking.csv")
_SAVINGS_APRIL = str(FIXTURES / "transfer_savings.csv")
_SAVINGS_IBAN = "DE44500105175407324931"
_TRANSFER_RULE = f'[[rule]]\ntransfer = "Savings"\n[rule.when]\niban = "{_SAVINGS_IBAN}"\n'
_REMITTANCE_RULE = '[[rule]]\nremittance = "IndianBank"\nunit = "INR"\n[rule.when]\ncounterparty = "Fernweh Transfer"\n'
_TRANSFERS = str(Path(__file__).parent.parent / "docs" / "examples" / "transfers.csv")
_SAVINGS_LATE = str(Path(__file__).parent.parent / "docs" / "examples" / "savings-late.csv")
_REMITTANCE_CSV = str(Path(__file__).parent.parent / "docs" / "examples" / "remittance.csv")


def _import(session_factory: sessionmaker, account: str, path: str) -> str:
    return _ok(session_factory, "import", "kohle-deutsche-bank", account, path)


@pytest.fixture
def banked(session_factory: sessionmaker, pin_today: Callable[[date], None]) -> sessionmaker:
    """Groups 1-3: Checking, Savings and Groceries. The first import creates the
    unclassified accounts and EUR."""
    pin_today(TODAY)
    _add_people(session_factory)
    for name, kind in (("Checking", "asset"), ("Savings", "asset"), ("Groceries", "expense")):
        _ok(session_factory, "account", "add", name, "--type", kind)
    return session_factory


def _import_reports(session_factory: sessionmaker) -> list[str]:
    return [
        _ok(session_factory, *argv)
        for argv in (
            ["ledger-entries", "list-unclassified"],
            ["transfer", "list-unmirrored"],
            ["report", "balance", "Checking"],
            ["report", "balance", "Savings"],
            ["report", "net-worth"],
            ["ledger-entries", "list", "Checking", "--from", "2026-01-01", "--to", "2026-12-31"],
            ["ledger-entries", "list", "Savings", "--from", "2026-01-01", "--to", "2026-12-31"],
        )
    ]


def _classifications(session_factory: sessionmaker) -> list[tuple]:
    with session_factory() as session:
        table = base.metadata.tables["classifications"]
        return [tuple(row) for row in session.execute(select(table).order_by(table.c.id))]


def test_an_import_into_the_wrong_account_is_in_no_report_once_undone(banked: sessionmaker) -> None:
    before = _import_reports(banked)

    assert _import(banked, "Savings", _CHECKING_APRIL) == "Import succeeded, 3 entries imported\n"
    assert _import_reports(banked) != before

    assert _ok(banked, "undo") == "Undid group 4: import Savings (3 entries)\n"

    assert _import_reports(banked) == before
    assert _ok(banked, "ledger-entries", "list-unclassified") == "No unclassified lines\n"
    assert "Move to savings" not in _ok(banked, "ledger-entries", "list", "Savings", "--from", "2026-01-01", "--to", "2026-12-31")


def test_the_same_file_is_imported_again_after_the_undo(banked: sessionmaker) -> None:
    _import(banked, "Savings", _CHECKING_APRIL)
    _ok(banked, "undo")

    assert _import(banked, "Checking", _CHECKING_APRIL) == "Import succeeded, 3 entries imported\n"
    assert "Move to savings" in _ok(banked, "ledger-entries", "list", "Checking", "--from", "2026-01-01", "--to", "2026-12-31")
    assert _ok(banked, "report", "balance", "Savings") == "No holdings\n"

    # Dedup reads live entries only, so the account it first went into takes it again.
    _ok(banked, "undo")
    assert _import(banked, "Savings", _CHECKING_APRIL) == "Import succeeded, 3 entries imported\n"
    assert _ok(banked, "ledger-entries", "list-unclassified").count("Unclassified") == 3


def test_a_file_that_is_still_in_effect_is_not_imported_twice(banked: sessionmaker) -> None:
    _import(banked, "Checking", _CHECKING_APRIL)

    assert _import(banked, "Checking", _CHECKING_APRIL) == "Import succeeded, 0 entries imported\n"


def test_an_undone_import_stays_in_the_classifications_table_as_deleted_rows(banked: sessionmaker) -> None:
    _import(banked, "Savings", _CHECKING_APRIL)
    imported = _classifications(banked)
    _ok(banked, "undo")
    _import(banked, "Checking", _CHECKING_APRIL)

    with banked() as session:
        rows = session.scalars(select(Classification).order_by(Classification.id)).all()
        entries = session.scalars(select(JournalEntry).where(JournalEntry.deleted_at.is_not(None))).all()

    assert len(imported) == 3
    assert [c.deleted_at is not None for c in rows] == [True, True, True, False, False, False]
    assert [c.journal_entry_id for c in rows[:3]] == [e.id for e in entries]
    # What the first import recorded is kept as it was written.
    assert [(c.proposed_account_id, c.final_account_id, c.kind) for c in rows[:3]] == [
        (row[2], row[5], row[7]) for row in imported
    ]


def test_a_redone_import_brings_back_its_entries_and_classifications(banked: sessionmaker) -> None:
    _import(banked, "Checking", _CHECKING_APRIL)
    imported = _import_reports(banked)
    classified = _classifications(banked)
    _ok(banked, "undo")

    assert _ok(banked, "redo") == "Redid group 4: import Checking (3 entries)\n"

    assert _import_reports(banked) == imported
    assert _classifications(banked) == classified


def test_the_undo_of_an_import_lists_what_it_removed(banked: sessionmaker) -> None:
    _import(banked, "Checking", _CHECKING_APRIL)
    _ok(banked, "undo")

    listed = _ok(banked, "history").splitlines()[2:12]

    assert [line.split()[-3:] for line in listed if "classifications" in line] == [
        ["classifications", "3", "deleted"],
        ["classifications", "2", "deleted"],
        ["classifications", "1", "deleted"],
    ]


def _transfer_rule(banked: sessionmaker, tmp_path: Path) -> None:
    _apply_rules(banked, tmp_path, _TRANSFER_RULE)


def test_undoing_the_import_that_absorbed_a_mirror_leaves_the_transfer_unmirrored(
    banked: sessionmaker, tmp_path: Path
) -> None:
    _transfer_rule(banked, tmp_path)
    _import(banked, "Checking", _CHECKING_APRIL)
    waiting = _import_reports(banked)
    _import(banked, "Savings", _SAVINGS_APRIL)
    absorbed = _ok(banked, "report", "balance", "Savings")

    assert _ok(banked, "undo") == "Undid group 6: import Savings (2 entries)\n"

    assert _import_reports(banked) == waiting
    # The mirror row is imported and absorbed again.
    assert _import(banked, "Savings", _SAVINGS_APRIL) == "Import succeeded, 2 entries imported\n"
    assert _ok(banked, "report", "balance", "Savings") == absorbed


def test_undoing_the_import_that_cancelled_a_fall_through_restores_the_row(
    banked: sessionmaker, tmp_path: Path
) -> None:
    _transfer_rule(banked, tmp_path)
    # Savings' own row arrives first and falls through to its bucket.
    _import(banked, "Savings", _SAVINGS_APRIL)
    fell_through = _import_reports(banked)
    classifications = _classifications(banked)
    assert "Move to savings" in fell_through[0]

    _import(banked, "Checking", _CHECKING_APRIL)
    assert "Move to savings" not in _ok(banked, "ledger-entries", "list-unclassified")
    assert _classifications(banked)[0] != classifications[0]

    assert _ok(banked, "undo") == "Undid group 6: import Checking (3 entries)\n"

    assert _import_reports(banked) == fell_through
    # Every column of the row that had been cancelled is back as it was.
    assert _classifications(banked)[:2] == classifications
    assert _ok(banked, "redo") == "Redid group 6: import Checking (3 entries)\n"
    assert "Move to savings" not in _ok(banked, "ledger-entries", "list-unclassified")


def test_an_import_is_refused_while_a_later_import_absorbed_its_transfer(
    banked: sessionmaker, tmp_path: Path
) -> None:
    _transfer_rule(banked, tmp_path)
    _import(banked, "Checking", _CHECKING_APRIL)
    _import(banked, "Savings", _SAVINGS_APRIL)

    message = _refused(banked, "undo", "5")

    assert message.startswith("Error: Cannot undo group 5 (import Checking (3 entries)): ")
    assert "group 6 (import Savings (2 entries))" in message
    assert "Undo 6 first." in message

    _ok(banked, "undo", "6")
    assert _ok(banked, "undo", "5") == "Undid group 5: import Checking (3 entries)\n"


def test_an_import_is_refused_while_a_later_import_cancelled_its_fall_through(
    banked: sessionmaker, tmp_path: Path
) -> None:
    _transfer_rule(banked, tmp_path)
    _import(banked, "Savings", _SAVINGS_APRIL)
    _import(banked, "Checking", _CHECKING_APRIL)

    message = _refused(banked, "undo", "5")

    assert "group 6 (import Checking (3 entries))" in message


def test_an_import_is_refused_while_a_line_of_it_was_reclassified(banked: sessionmaker) -> None:
    _import(banked, "Checking", _CHECKING_APRIL)
    _ok(banked, "ledger-entries", "reclassify", "2", "Groceries")

    message = _refused(banked, "undo", "4")

    assert "group 5 (ledger-entries reclassify 2 → Groceries)" in message
    assert message.endswith("Undo 5 first.\n")
    assert _ok(banked, "undo") == "Undid group 5: ledger-entries reclassify 2 → Groceries\n"
    assert _ok(banked, "undo") == "Undid group 4: import Checking (3 entries)\n"


def test_an_import_is_refused_while_a_line_of_it_was_split(banked: sessionmaker) -> None:
    _ok(banked, "account", "add", "Jonas", "--type", "asset", "--parent", "People")
    _import(banked, "Checking", _CHECKING_APRIL)
    _ok(banked, "ledger-entries", "split", "2", "--mine", "11.20", "--share", "Jonas:20")

    message = _refused(banked, "undo", "5")

    assert "group 6 (ledger-entries split 2 (1 shares))" in message
    assert message.endswith("Undo 6 first.\n")
    _ok(banked, "undo", "6")
    assert _ok(banked, "undo", "5") == "Undid group 5: import Checking (3 entries)\n"


def test_an_import_is_refused_while_a_line_of_it_was_joined(banked: sessionmaker, tmp_path: Path) -> None:
    _transfer_rule(banked, tmp_path)
    _import(banked, "Checking", _TRANSFERS)
    # Savings' row arrives more than three days late, so it falls through.
    _import(banked, "Savings", _SAVINGS_LATE)
    _ok(banked, "transfer", "join", "3", "1")

    message = _refused(banked, "undo", "6")

    assert "group 7 (transfer join 3 → 1)" in message
    _ok(banked, "undo", "7")
    assert _ok(banked, "undo", "6") == "Undid group 6: import Savings (1 entries)\n"


def test_an_import_is_refused_while_a_line_of_it_was_completed(banked: sessionmaker, tmp_path: Path) -> None:
    _ok(banked, "account", "add", "IndianBank", "--type", "asset")
    _ok(banked, "unit", "add", "INR", "Indian rupee", "--kind", "currency")
    _apply_rules(banked, tmp_path, _REMITTANCE_RULE)
    _import(banked, "Checking", _REMITTANCE_CSV)
    _ok(banked, "remittance", "complete", "1", "90000")

    message = _refused(banked, "undo", "7")

    assert "group 8 (remittance complete 1 (90000 INR))" in message
    _ok(banked, "undo", "8")
    assert _ok(banked, "undo", "7") == "Undid group 7: import Checking (1 entries)\n"


# --- Undoing corrections and `kohle-cli classification-rules run` runs (issue 144) -----------------

_ALDI_RULE = '[[rule]]\naccount = "Groceries"\n[rule.when]\nany_field = "ALDI"\n'


def _correction_reports(session_factory: sessionmaker) -> list[str]:
    return [
        *_import_reports(session_factory),
        *(
            _ok(session_factory, *argv)
            for argv in (
                ["remittance", "list-pending"],
                ["report", "owed"],
                ["report", "balance", "Groceries"],
                ["report", "balance", "Unclassified Expense"],
            )
        ),
    ]


def test_undoing_a_classify_rules_run_returns_its_lines_to_unclassified(banked: sessionmaker, tmp_path: Path) -> None:
    _import(banked, "Checking", _CHECKING_APRIL)
    _apply_rules(banked, tmp_path, _ALDI_RULE)
    before = _correction_reports(banked)
    classifications = _classifications(banked)
    assert "ALDI" in _ok(banked, "ledger-entries", "list-unclassified")
    assert _ok(banked, "classification-rules", "run", "--yes").endswith("Moved 1 line(s)\n")
    moved = _correction_reports(banked)
    assert moved != before

    assert _ok(banked, "undo") == "Undid group 6: classification-rules run (1 lines)\n"

    assert _correction_reports(banked) == before
    assert "ALDI" in _ok(banked, "ledger-entries", "list-unclassified")
    assert _classifications(banked) == classifications
    assert _ok(banked, "redo") == "Redid group 6: classification-rules run (1 lines)\n"
    assert _correction_reports(banked) == moved


def test_a_classify_rules_run_is_made_again_after_its_undo(banked: sessionmaker, tmp_path: Path) -> None:
    _import(banked, "Checking", _CHECKING_APRIL)
    _apply_rules(banked, tmp_path, _ALDI_RULE)
    _ok(banked, "classification-rules", "run", "--yes")
    moved = _correction_reports(banked)
    _ok(banked, "undo")

    assert _ok(banked, "classification-rules", "run", "--yes").endswith("Moved 1 line(s)\n")

    assert _correction_reports(banked) == moved


def test_undoing_a_classify_rules_run_that_absorbed_a_mirror_leaves_the_transfer_waiting(
    banked: sessionmaker, tmp_path: Path
) -> None:
    # Neither statement meets a rule on import; the run moves the transfer and
    # absorbs the other side in one group.
    _import(banked, "Checking", _CHECKING_APRIL)
    _import(banked, "Savings", _SAVINGS_APRIL)
    _apply_rules(banked, tmp_path, _TRANSFER_RULE)
    before = _correction_reports(banked)
    classifications = _classifications(banked)
    assert _ok(banked, "classification-rules", "run", "--yes").endswith("Moved 2 line(s)\n")
    moved = _correction_reports(banked)

    assert _ok(banked, "undo") == "Undid group 7: classification-rules run (2 lines)\n"

    assert _correction_reports(banked) == before
    assert _classifications(banked) == classifications
    _ok(banked, "redo")
    assert _correction_reports(banked) == moved


def test_undoing_a_reclassify_puts_the_line_back_and_clears_corrected(banked: sessionmaker) -> None:
    _import(banked, "Checking", _CHECKING_APRIL)
    before = _correction_reports(banked)
    classifications = _classifications(banked)
    assert _ok(banked, "ledger-entries", "reclassify", "2", "Groceries") == "Reclassified entry 2 to Groceries\n"
    corrected = _correction_reports(banked)
    assert corrected != before

    assert _ok(banked, "undo") == "Undid group 5: ledger-entries reclassify 2 → Groceries\n"

    assert _correction_reports(banked) == before
    # `corrected` is a column of the row, so it goes back with the rest.
    assert _classifications(banked) == classifications
    assert _ok(banked, "redo") == "Redid group 5: ledger-entries reclassify 2 → Groceries\n"
    assert _correction_reports(banked) == corrected
    # The command itself is as before: a fresh `kohle-cli ledger-entries reclassify` sets `corrected` again.
    _ok(banked, "undo")
    assert _ok(banked, "ledger-entries", "reclassify", "2", "Groceries") == "Reclassified entry 2 to Groceries\n"
    assert _correction_reports(banked) == corrected
    assert _corrected_flags(banked) == [False, True, False]


def _corrected_flags(session_factory: sessionmaker) -> list[bool]:
    with session_factory() as session:
        return [
            c.corrected
            for c in session.scalars(
                select(Classification).where(Classification.deleted_at.is_(None)).order_by(Classification.id)
            )
        ]


@pytest.fixture
def jonas(banked: sessionmaker) -> sessionmaker:
    _ok(banked, "account", "add", "Jonas", "--type", "asset", "--parent", "People")
    _import(banked, "Checking", _CHECKING_APRIL)
    return banked


def test_undoing_a_split_removes_it_and_the_line_can_be_split_again(jonas: sessionmaker) -> None:
    before = _correction_reports(jonas)
    _ok(jonas, "ledger-entries", "split", "2", "--mine", "11.20", "--share", "Jonas:20")
    split = _correction_reports(jonas)
    assert split != before

    assert _ok(jonas, "undo") == "Undid group 6: ledger-entries split 2 (1 shares)\n"

    assert _correction_reports(jonas) == before
    assert _ok(jonas, "redo") == "Redid group 6: ledger-entries split 2 (1 shares)\n"
    assert _correction_reports(jonas) == split
    # The split row of the first split is deleted, so the line is split anew.
    _ok(jonas, "undo")
    _ok(jonas, "ledger-entries", "split", "2", "--mine", "11.20", "--share", "Jonas:20")
    assert _correction_reports(jonas) == split


def test_undoing_an_unsplit_brings_the_split_back(jonas: sessionmaker) -> None:
    _ok(jonas, "ledger-entries", "split", "2", "--mine", "11.20", "--share", "Jonas:20")
    split = _correction_reports(jonas)
    _ok(jonas, "ledger-entries", "unsplit", "2")
    unsplit = _correction_reports(jonas)
    assert unsplit != split

    assert _ok(jonas, "undo") == "Undid group 7: ledger-entries unsplit 2\n"

    assert _correction_reports(jonas) == split
    assert _ok(jonas, "redo") == "Redid group 7: ledger-entries unsplit 2\n"
    assert _correction_reports(jonas) == unsplit
    # Split again from the unsplit state, as the command always could.
    _ok(jonas, "ledger-entries", "split", "2", "--mine", "11.20", "--share", "Jonas:20")
    assert _correction_reports(jonas) == split


def test_a_split_is_refused_while_a_later_unsplit_used_it(jonas: sessionmaker) -> None:
    _ok(jonas, "ledger-entries", "split", "2", "--mine", "11.20", "--share", "Jonas:20")
    _ok(jonas, "ledger-entries", "unsplit", "2")

    message = _refused(jonas, "undo", "6")

    assert "group 7 (ledger-entries unsplit 2)" in message
    assert message.endswith("Undo 7 first.\n")
    _ok(jonas, "undo", "7")
    assert _ok(jonas, "undo", "6") == "Undid group 6: ledger-entries split 2 (1 shares)\n"


def test_undoing_a_resplit_restores_the_earlier_split(jonas: sessionmaker) -> None:
    _ok(jonas, "ledger-entries", "split", "2", "--mine", "11.20", "--share", "Jonas:20")
    first = _correction_reports(jonas)
    _ok(jonas, "ledger-entries", "split", "2", "--mine", "21.20", "--share", "Jonas:10")
    assert _correction_reports(jonas) != first

    _ok(jonas, "undo")

    assert _correction_reports(jonas) == first


@pytest.fixture
def late_transfer(banked: sessionmaker, tmp_path: Path) -> sessionmaker:
    """Groups 4-6: the transfer rule, a statement of transfers and the late
    mirror row, which falls through."""
    _apply_rules(banked, tmp_path, _TRANSFER_RULE)
    _import(banked, "Checking", _TRANSFERS)
    _import(banked, "Savings", _SAVINGS_LATE)
    return banked


def test_undoing_a_join_leaves_the_late_row_unjoined(late_transfer: sessionmaker) -> None:
    before = _correction_reports(late_transfer)
    classifications = _classifications(late_transfer)
    assert _ok(late_transfer, "transfer", "join", "3", "1") == "Joined entry 3 to transfer 1\n"
    joined = _correction_reports(late_transfer)
    assert joined != before

    assert _ok(late_transfer, "undo") == "Undid group 7: transfer join 3 → 1\n"

    assert _correction_reports(late_transfer) == before
    assert _classifications(late_transfer) == classifications
    assert _ok(late_transfer, "redo") == "Redid group 7: transfer join 3 → 1\n"
    assert _correction_reports(late_transfer) == joined


def test_undoing_an_unjoin_joins_the_row_again(late_transfer: sessionmaker) -> None:
    _ok(late_transfer, "transfer", "join", "3", "1")
    joined = _correction_reports(late_transfer)
    _ok(late_transfer, "transfer", "unjoin", "3")
    unjoined = _correction_reports(late_transfer)
    assert unjoined != joined

    assert _ok(late_transfer, "undo") == "Undid group 8: transfer unjoin 3\n"

    assert _correction_reports(late_transfer) == joined
    _ok(late_transfer, "redo")
    assert _correction_reports(late_transfer) == unjoined
    # The row was marked corrected by the unjoin, so no run absorbs it again.
    assert _corrected_flags(late_transfer)[2]


@pytest.fixture
def remitted(banked: sessionmaker, tmp_path: Path) -> sessionmaker:
    _ok(banked, "account", "add", "IndianBank", "--type", "asset")
    _ok(banked, "unit", "add", "INR", "Indian rupee", "--kind", "currency")
    _apply_rules(banked, tmp_path, _REMITTANCE_RULE)
    _import(banked, "Checking", _REMITTANCE_CSV)
    return banked


def test_undoing_a_completed_remittance_makes_it_pending_again(remitted: sessionmaker) -> None:
    before = _correction_reports(remitted)
    assert _ok(remitted, "remittance", "list-pending") != "No pending remittances\n"
    _ok(remitted, "remittance", "complete", "1", "90000")
    completed = _correction_reports(remitted)
    assert completed != before

    assert _ok(remitted, "undo") == "Undid group 8: remittance complete 1 (90000 INR)\n"

    assert _correction_reports(remitted) == before
    assert _ok(remitted, "redo") == "Redid group 8: remittance complete 1 (90000 INR)\n"
    assert _correction_reports(remitted) == completed
    # Completing again after an undo posts a new completion.
    _ok(remitted, "undo")
    _ok(remitted, "remittance", "complete", "1", "90000")
    assert _correction_reports(remitted) == completed


def test_undoing_an_uncomplete_completes_the_remittance_again(remitted: sessionmaker) -> None:
    _ok(remitted, "remittance", "complete", "1", "90000")
    completed = _correction_reports(remitted)
    _ok(remitted, "remittance", "uncomplete", "1")
    pending = _correction_reports(remitted)
    assert pending != completed

    assert _ok(remitted, "undo") == "Undid group 9: remittance uncomplete 1\n"

    assert _correction_reports(remitted) == completed
    # A second uncomplete after the undo of the first reverses the completion
    # anew; its reversal carries the same `reverses` key as the undone one.
    _ok(remitted, "remittance", "uncomplete", "1")
    assert _correction_reports(remitted) == pending
    _ok(remitted, "undo")
    _ok(remitted, "redo")
    assert _correction_reports(remitted) == pending


def test_a_remittance_completion_is_refused_while_its_uncomplete_is_in_effect(remitted: sessionmaker) -> None:
    _ok(remitted, "remittance", "complete", "1", "90000")
    _ok(remitted, "remittance", "uncomplete", "1")

    message = _refused(remitted, "undo", "8")

    assert "group 9 (remittance uncomplete 1)" in message
    assert message.endswith("Undo 9 first.\n")


def test_every_correction_group_can_be_undone_back_to_the_first_import(late_transfer: sessionmaker) -> None:
    # Bare undo walks back through whatever the corrections wrote, newest first.
    before = _correction_reports(late_transfer)
    _ok(late_transfer, "transfer", "join", "3", "1")
    _ok(late_transfer, "transfer", "unjoin", "3")
    _ok(late_transfer, "ledger-entries", "reclassify", "2", "Groceries")

    for expected in ("ledger-entries reclassify 2 → Groceries", "transfer unjoin 3", "transfer join 3 → 1"):
        assert expected in _ok(late_transfer, "undo")

    assert _correction_reports(late_transfer) == before


def test_a_group_with_splits_is_undone_by_the_generic_revert(jonas: sessionmaker) -> None:
    _ok(jonas, "ledger-entries", "split", "2", "--mine", "11.20", "--share", "Jonas:20")

    _ok(jonas, "undo")

    with jonas() as session:
        split = session.scalars(select(Split)).one()
    assert split.deleted_at is not None


def test_a_group_that_changed_a_column_and_changed_it_back_is_undone_as_an_empty_group(
    capped: sessionmaker,
) -> None:
    def there_and_back(ctx: DbTransactionContext) -> Result[None, Exception]:
        ctx.label = "there and back"
        for amount in (Decimal(999), Decimal(250)):
            written = set_columns_service(ctx, "cap_entries", 1, {"amount": amount})
            if written.is_err:
                return Result.err(written.unwrap_err())
        return Result.ok(None)

    with capped() as session:
        DbTransaction[None, Exception](session).execute(there_and_back).unwrap()
    before = _snapshot(capped)

    assert _ok(capped, "undo") == "Undid group 4: there and back\n"

    # Nothing was left to write, but the undo is recorded: the group is undone
    # and a bare undo goes on to the write before it.
    assert _snapshot(capped)["operations"] == before["operations"]
    assert len(_snapshot(capped)["operation_groups"]) == len(before["operation_groups"]) + 1
    assert _ok(capped, "undo") == "Undid group 3: spending-cap set Groceries 250 from 2026-01-01\n"
    assert _cap(capped) == "200.00"
    assert _ok(capped, "redo") == "Redid group 3: spending-cap set Groceries 250 from 2026-01-01\n"
    assert _ok(capped, "redo") == "Redid group 4: there and back\n"
    assert _cap(capped) == "250.00"


def test_a_group_written_before_before_values_were_kept_is_refused_with_a_message(
    session_factory: sessionmaker,
) -> None:
    _ok(session_factory, "account", "add", "Groceries")
    with session_factory() as session:
        session.add(OperationGroup(id=2, label="spending-cap set Groceries 250 from 2026-01-01"))
        session.add(Operation(group_id=2, entity_type="cap_entries", entity_id=1, action="update"))
        session.commit()

    assert _refused(session_factory, "undo", "2") == (
        "Error: Group 2 (spending-cap set Groceries 250 from 2026-01-01) cannot be undone\n"
    )
