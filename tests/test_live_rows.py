"""Read guard — no read ever returns a soft-deleted row.

Issue 140-144. Design `dev/design/undo-delete-edit.md` §5.2, §13.1, §17.3.
The guard gives every live row of the tables in `_GHOSTS` soft-deleted twins and
requires every read command to print what it printed before. Its scope is every
soft-deletable table but the trail's own; issue 145 asserts that it is complete.
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

import pytest
from click.testing import CliRunner
from sqlalchemy import Column, event, insert, select
from sqlalchemy.orm import Session, sessionmaker

from kohle.app.cli.cli import cli
from kohle.core.result import Result
from kohle.db.connection import base
from kohle.domain.models import (
    Account,
    AccountType,
    Classification,
    JournalEntry,
    JournalLine,
    SoftDeletable,
    Split,
)
from kohle.infrastructure import transaction_context
from kohle.infrastructure.crud import soft_delete_stamp
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.services.classification_services import rerun_candidates_service
from kohle.use_cases import settings
from kohle.use_cases.prices import ListPriceTargets
from tests.cli_tree import command_path, leaf_commands
from tests.pre_feature_baseline import TODAY
from tests.undo_baseline import run_script

_DELETED = soft_delete_stamp()

# Per table in scope, what makes a ghost differ from the live row it copies. A
# verbatim twin alone would go unseen where the latest row wins, or where rows
# are keyed into a dict.
_GHOSTS: dict[str, dict[str, object]] = {
    "prices": {"price_date": TODAY, "price": Decimal(999)},
    "price_bindings": {"symbol": "GHOST"},
    "settings": {"value": "ghost"},
    "sampling_rule_lists": {"rules": "mid-month: day 3; mid-month: day 4"},
    "calendar_entries": {"effective_from": date(2026, 2, 1), "code": "DE-HB"},
    "payday_entries": {"effective_from": date(2026, 2, 1), "rule": "last thu", "employer": "Ghost GmbH"},
    "cap_entries": {"effective_from": date(2026, 6, 10), "amount": Decimal(1), "rule": "day 1"},
    "accounts": {"name": "Ghost Account", "iban": None},
    "units": {"identifier": "GHOST", "name": "Ghost unit"},
    "split_groups": {"name": "Ghost Trip"},
    "rules": {"priority": 0, "note": "ghost"},
    # An entry is twinned with its lines; a line also gets a ghost of its own on
    # a live entry.
    "journal_entries": {"entry_date": date(2026, 1, 15), "description": "ghost entry"},
    "journal_lines": {"quantity": Decimal(999)},
    "classifications": {"corrected": True},
    # The script's own split is unsplit, so it has no current allocation; the
    # ghost has one, which every split read would count.
    "splits": {"adjusting_entry_id": 19},
}

_READ_ARGV: list[list[str]] = [
    ["setting", "list"],
    ["net-worth-sampling", "list"],
    ["workday-calendar", "list"],
    ["payday", "list"],
    ["payday", "dates", "--from", "2026-01-01"],
    ["spending-cap", "list"],
    ["report", "budget", "--from", "2026-01-01"],
    ["report", "spending", "--from", "2026-01-01", "--to", "2026-01-31"],
    ["account", "list"],
    ["unit", "list"],
    ["plugin", "list"],
    ["ledger-entries", "list", "Checking", "--from", "2026-01-01", "--to", "2026-12-31"],
    ["report", "balance", "Checking"],
    ["report", "balance", "Depot"],
    ["history"],
    ["classification-rules", "show"],
    ["ledger-entries", "list-unclassified"],
    ["transfer", "list-unmirrored"],
    ["remittance", "list-pending"],
    ["report", "owed"],
    ["report", "owed", "--by-group"],
    ["report", "settle-up"],
    ["report", "net-worth"],
    ["report", "open-positions"],
    ["report", "realised-gains"],
    ["report", "net-worth-history", "--from", "2026-01-01"],
]


@pytest.fixture
def built(session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch, pin_today) -> sessionmaker:
    """The ledger of the undo oracle's script, which drives every command."""
    # The registry is empty, and the script's setting set needs a key to store.
    monkeypatch.setitem(settings.SETTINGS, "colour", Result.ok)
    run_script(session_factory)
    # The oracle script has no payday write until 186, so the guard's ledger gets one here.
    written = CliRunner().invoke(
        cli, ["payday", "set", "--from", "start", "last workday", "--account", "Salary"], obj=session_factory
    )
    assert written.exit_code == 0, written.output
    pin_today(TODAY)
    return session_factory


def _reads(session_factory: sessionmaker) -> list[tuple[str, int, str]]:
    runner = CliRunner()
    seen = []
    for argv in _READ_ARGV:
        result = runner.invoke(cli, argv, obj=session_factory)
        seen.append((" ".join(argv), result.exit_code, result.output))
    # No command shows the price bindings; what price fetch would ask does.
    targets = ListPriceTargets(session_factory()).execute()
    seen.append(("price targets", int(targets.is_err), repr(targets.map(lambda t: (t.by_plugin, t.unbound)))))
    return seen


def _add_ghosts(session_factory: sessionmaker, table_name: str) -> None:
    table = base.metadata.tables[table_name]
    lines = base.metadata.tables["journal_lines"]
    with session_factory() as session:
        live = session.execute(select(table).where(table.c.deleted_at.is_(None))).mappings().all()
        assert live, f"the ledger has no {table_name} row to twin"
        for row in live:
            twin = {name: value for name, value in row.items() if name != "id"} | {"deleted_at": _DELETED}
            for changed in (twin, twin | _GHOSTS[table_name]):
                copy_id = session.execute(insert(table).values(changed)).inserted_primary_key[0]
                if table_name == "journal_entries":
                    owned = session.execute(select(lines).where(lines.c.entry_id == row["id"])).mappings().all()
                    for line in owned:
                        ghost = {name: value for name, value in line.items() if name != "id"}
                        session.execute(insert(lines).values(ghost | {"entry_id": copy_id, "deleted_at": _DELETED}))
        session.commit()


def test_no_read_command_returns_a_soft_deleted_row(built: sessionmaker) -> None:
    before = _reads(built)
    assert [(argv, code) for argv, code, _ in before if code != 0] == []

    for table in _GHOSTS:
        _add_ghosts(built, table)

    assert _reads(built) == before


@contextmanager
def _without_the_filter() -> Iterator[None]:
    listener = transaction_context._live_rows_only
    event.remove(Session, "do_orm_execute", listener)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", listener)


# Every rule read filters retired rules for itself, so removing the listener
# changes no output and there is nothing for this check to notice.
@pytest.mark.parametrize("table", sorted(set(_GHOSTS) - {"rules"}))
def test_the_guard_notices_an_unfiltered_read_of_each_table(built: sessionmaker, table: str) -> None:
    before = _reads(built)
    _add_ghosts(built, table)

    with _without_the_filter():
        assert _reads(built) != before


def test_the_guard_reads_every_command_that_opens_the_ledger() -> None:
    commands: Mapping[str, Any] = leaf_commands()
    reading = {name for name, command in commands.items() if command.opens_ledger and not command.writes}

    assert {command_path(argv) for argv in _READ_ARGV} == reading


def _dummy(column: Column) -> object:
    python_type = column.type.python_type
    if issubclass(python_type, Enum):
        return next(iter(python_type))
    return {int: 1, str: "x", bool: False, Decimal: Decimal(1), date: date(2026, 1, 1), datetime: _DELETED}[python_type]


_SOFT_DELETABLE = sorted(
    (m.class_ for m in base.registry.mappers if issubclass(m.class_, SoftDeletable)), key=lambda c: c.__name__
)


@pytest.mark.parametrize("model", _SOFT_DELETABLE, ids=lambda model: model.__tablename__)
def test_a_service_sees_live_rows_only_unless_it_asks(session: Session, model: Any) -> None:
    table = model.__table__
    values = {c.name: _dummy(c) for c in table.columns if not c.nullable and not c.primary_key}
    inserted = session.connection().execute(insert(table).values(values | {"deleted_at": _DELETED}))
    row_id = inserted.lastrowid
    session.commit()
    ctx = DbTransactionContext(session)

    def ids(**options: bool) -> list[int]:
        query = select(model.id).where(model.id == row_id).execution_options(**options)
        return ctx.run(lambda s: list(s.scalars(query))).unwrap()

    assert ids() == []
    assert ctx.run(lambda s: s.get(model, row_id)).unwrap() is None
    assert ids(include_deleted=True) == [row_id]
    # Outside a service a raw session still sees every row.
    assert session.get(model, row_id) is not None


@pytest.mark.parametrize(
    ("deleted", "statement_account", "found"),
    [
        # a soft-deleted split does not hide the line it split
        (Split, None, 1),
        # a soft-deleted line does not tie the entry to the statement account
        (JournalLine, 2, 0),
    ],
)
def test_rerun_candidates_ignores_soft_deleted_rows_in_its_exists_clauses(
    session: Session, deleted: type, statement_account: int | None, found: int
) -> None:
    # A bare exists() is not reached by the criteria, so the service filters it.
    session.add_all(
        [
            Account(id=1, name="Unclassified Expense", type=AccountType.expense),
            Account(id=2, name="Checking", type=AccountType.asset),
            JournalEntry(id=1, entry_date=date(2026, 1, 5), reference="r1"),
            Classification(journal_entry_id=1, proposed_account_id=1, final_account_id=1),
        ]
    )
    line = JournalLine(entry_id=1, account_id=2, unit_id=1, quantity=1, unit_price=1, is_debit=False)
    session.add(line)
    if deleted is Split:
        session.add(Split(journal_entry_id=1, deleted_at=_DELETED))
    else:
        line.deleted_at = _DELETED
    session.commit()
    ctx = DbTransactionContext(session)

    candidates = rerun_candidates_service(ctx, [1], statement_account).unwrap()

    assert len(candidates) == found
