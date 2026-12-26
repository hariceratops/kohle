"""Group labels, the not-undoable mark, before- and after-values and `history` (issues 137, 138).
Design undo-delete-edit §2, §3, §4, §9.1."""

from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
import time_machine
from click.testing import CliRunner
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from kohle.app.cli.cli import cli
from kohle.core.result import Result
from kohle.domain.models import (
    AccountType,
    CalendarEntry,
    JournalEntry,
    JournalLine,
    Operation,
    OperationGroup,
    UnitKind,
)
from kohle.infrastructure.crud import crud_delete, crud_update
from kohle.infrastructure.infra_errors import InfrastructureError, LedgerBusy
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import DbTransaction
from kohle.use_cases import settings
from kohle.use_cases.accounts import AddAccount
from kohle.use_cases.budgeting import EndCap, SetCap
from kohle.use_cases.journal import RecordJournalEntry
from kohle.use_cases.operations import Change, ListOperations
from kohle.use_cases.posting import LineSpec
from kohle.use_cases.settings import SetSettings
from kohle.use_cases.units import AddUnit
from tests.undo_baseline import run_script

# One label per group the oracle script writes, in order: it drives every
# command that writes except init, migrate and setting set.
SCRIPT_LABELS = [
    "account add Checking",
    "account add Depot",
    "account add Salary",
    "account add Groceries",
    "account add Rent",
    "account add People",
    "account add Alice",
    "account add Savings",
    "account add Holiday",
    "unit add EUR",
    "unit add X1",
    "unit add X2",
    "unit add X3",
    "unit add DE0005190003",
    "workday-calendar set start DE-BY",
    "workday-calendar set 2026-03-01 DE-NW",
    "record 2026-01-02 salary 3000",
    "record 2026-01-03 rent 900",
    "record 2026-01-10 buy X1 10",
    "record 2026-02-10 buy X1 again 5",
    "record 2026-02-12 buy X2 8",
    "record 2026-02-14 buy X3 3",
    "record 2026-04-01 sell X1 6",
    "record-split 2026-03-05 Groceries and gift (3 lines)",
    "record 2026-03-06 dinner 45.5",
    "split-group add Trip",
    "spending-cap set Groceries 100 from 2026-01-01",
    "spending-cap set Rent 950 from 2026-01-01",
    "spending-cap end Rent from 2026-05-01",
    "net-worth-sampling set mid-month: day 10; salary: last workday",
    "net-worth-sampling set mid-month: day 15; salary: last workday",
    "import Checking (4 entries)",
    "import Checking, Depot (3 entries)",
    "classification-rules load (1 added, 0 retired, 0 changed)",
    "classification-rules run (1 lines)",
    "ledger-entries reclassify 10 → Rent",
    "ledger-entries split 11 (1 shares)",
    "ledger-entries unsplit 11",
    "price set-source X1 file X1",
    "price set-source X2 file X2",
    "price fetch (2 closes)",
    "account add Nest",
    "account add IndianBank",
    "unit add INR",
    "classification-rules load (2 added, 0 retired, 0 changed)",
    # `kohle-cli classification-rules edit` shares the use case of `kohle-cli classification-rules load`, and so its label.
    "classification-rules load (1 added, 0 retired, 0 changed)",
    "import Checking (3 entries)",
    "import Nest (2 entries)",
    "import Checking (3 entries)",
    "import Nest (1 entries)",
    "transfer join 30 → 27",
    "transfer unjoin 30",
    "remittance complete 28 (9000 INR)",
    "remittance uncomplete 28",
    "remittance complete 28 (90000 INR)",
    "remittance complete 29 (90000 INR)",
]


def _groups(session_factory: sessionmaker) -> list[tuple[str | None, bool, int | None]]:
    with session_factory() as session:
        return [
            (g.label, g.undoable, g.undoes_group_id)
            for g in session.scalars(select(OperationGroup).order_by(OperationGroup.id))
        ]


def test_every_command_labels_its_group(session_factory: sessionmaker) -> None:
    run_script(session_factory)

    assert _groups(session_factory) == [(label, True, None) for label in SCRIPT_LABELS]


def test_set_setting_labels_its_group_and_a_write_of_nothing_leaves_none(
    session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(settings.SETTINGS, "colour", Result.ok)

    SetSettings(session_factory()).execute({"colour": "red"}).unwrap()
    SetSettings(session_factory()).execute({"colour": "red"}).unwrap()

    assert _groups(session_factory) == [("setting set colour=red", True, None)]


def test_record_journal_entry_labels_its_group_on_one_line(session: Session) -> None:
    checking = AddAccount(session).execute("Checking", AccountType.asset).unwrap()
    food = AddAccount(session).execute("Food", AccountType.expense).unwrap()
    euro = AddUnit(session).execute("EUR", "Euro", UnitKind.currency).unwrap()

    RecordJournalEntry(session).execute(
        date(2026, 3, 5),
        "r1",
        "Corner\nshop",
        [
            LineSpec(food.id, euro.id, Decimal(80), Decimal(1), is_debit=True),
            LineSpec(checking.id, euro.id, Decimal(80), Decimal(1), is_debit=False),
        ],
    ).unwrap()

    assert ListOperations(session).execute().unwrap()[0].label == "record 2026-03-05 Corner shop (2 lines)"


def test_init_is_labelled_and_not_undoable(write_init_toml, run_init) -> None:
    write_init_toml('workday-calendar = "DE-BW"\n')
    assert run_init().exit_code == 0

    listed = CliRunner().invoke(cli, ["history"])

    (row,) = [line.split() for line in listed.output.splitlines()[2:]]
    assert row[3:] == ["init", "not", "undoable", "calendar_entries", "1", "created"]


def test_list_operations_shows_each_groups_columns_once_with_local_time_and_undo_status(
    session_factory: sessionmaker,
) -> None:
    noon = datetime(2026, 6, 17, 12, 0)  # noqa: DTZ001 - naive UTC, as stored
    with session_factory() as session:
        session.add_all([
            OperationGroup(id=1, created_at=noon, undoable=False),
            OperationGroup(id=2, created_at=noon, label="account add Checking"),
            OperationGroup(id=3, created_at=noon, label="undo 2: account add Checking", undoes_group_id=2),
            Operation(group_id=1, entity_type="settings", entity_id=7, action="update"),
            Operation(group_id=2, entity_type="units", entity_id=1, action="create"),
            Operation(group_id=2, entity_type="accounts", entity_id=1, action="create"),
            Operation(group_id=3, entity_type="accounts", entity_id=1, action="delete"),
        ])
        session.commit()

    # Any instant will do: the ZoneInfo is what sets the local timezone.
    with time_machine.travel(datetime(2026, 6, 17, tzinfo=ZoneInfo("Asia/Kolkata")), tick=False):
        result = CliRunner().invoke(cli, ["history"], obj=session_factory)

    assert result.exit_code == 0, result.output
    header, rule, *rows = result.output.splitlines()
    # Cut on the rule line's column widths: cells may be blank or hold spaces.
    spans, start = [], 0
    for dashes in rule.split("  "):
        spans.append(slice(start, start + len(dashes)))
        start += len(dashes) + 2
    cells = [[line[span].strip() for span in spans] for line in [header, *rows]]
    assert cells == [
        ["group", "time", "label", "undo", "change"],
        ["3", "2026-06-17 17:30", "undo 2: account add Checking", "", "accounts 1 deleted"],
        ["2", "2026-06-17 17:30", "account add Checking", "undone by 3", "units 1 created"],
        ["", "", "", "", "accounts 1 created"],
        ["1", "2026-06-17 17:30", "", "not undoable", "settings 7 updated"],
    ]


def test_list_operations_on_an_empty_trail(session_factory: sessionmaker) -> None:
    result = CliRunner().invoke(cli, ["history"], obj=session_factory)

    assert result.output == "No operations\n"


def test_a_group_committed_now_carries_the_time_it_was_written(session_factory: sessionmaker) -> None:
    with time_machine.travel(datetime(2026, 6, 17, 9, tzinfo=UTC), tick=False):
        AddAccount(session_factory()).execute("Checking", AccountType.asset).unwrap()

    (group,) = ListOperations(session_factory()).execute().unwrap()
    assert group.created_at == datetime(2026, 6, 17, 9)  # noqa: DTZ001 - naive UTC, as stored


@crud_update
def _write_states(ctx: DbTransactionContext, entry_id: int, *states: str) -> Result[CalendarEntry, InfrastructureError | LedgerBusy]:
    def op(session: Session) -> CalendarEntry:
        entry = session.get_one(CalendarEntry, entry_id)
        for state in states:
            entry.code = state
            session.flush()
        return entry

    return ctx.run(op)


@pytest.mark.parametrize(
    ("states", "recorded"),
    [
        (["DE-BY"], []),
        (["DE-NW"], [("code", "DE-BY", "DE-NW")]),
        (["DE-NW", "DE-NI"], [("code", "DE-BY", "DE-NI")]),
        (["DE-NW", "DE-BY"], []),
    ],
    ids=["unchanged", "changed", "set-twice", "set-and-back"],
)
def test_an_update_records_one_operation_per_column_that_ends_up_changed(
    session: Session, states: list[str], recorded: list[tuple[str, str, str]]
) -> None:
    entry = CalendarEntry(effective_from=date(2026, 1, 1), code="DE-BY")
    session.add(entry)
    session.commit()
    entry_id = entry.id

    def use_case(ctx: DbTransactionContext) -> Result[CalendarEntry, InfrastructureError | LedgerBusy]:
        ctx.label = "test"
        return _write_states(ctx, entry_id, *states)

    DbTransaction[CalendarEntry, InfrastructureError | LedgerBusy](session).execute(use_case).unwrap()

    assert [(op.field, op.state, op.after_state) for op in session.scalars(select(Operation))] == recorded
    assert len(list(session.scalars(select(OperationGroup)))) == (1 if recorded else 0)


def test_a_column_left_out_of_a_row_inserted_in_the_same_transaction_was_null(session: Session) -> None:
    @crud_update
    def name_counterparty(ctx: DbTransactionContext) -> Result[JournalEntry, InfrastructureError | LedgerBusy]:
        def op(session: Session) -> JournalEntry:
            entry = JournalEntry(entry_date=date(2026, 1, 1), reference="r1")
            session.add(entry)
            session.flush()
            entry.counterparty_name = "Corner shop"
            return entry

        return ctx.run(op)

    ctx = DbTransactionContext(session)

    name_counterparty(ctx).unwrap()

    assert [(op.field, op.state, op.after_state) for op in ctx.transaction_steps] == [
        ("counterparty_name", None, "Corner shop")
    ]


def test_a_delete_drops_the_changes_captured_for_the_row_and_its_lines(session: Session) -> None:
    checking = AddAccount(session).execute("Checking", AccountType.asset).unwrap()
    food = AddAccount(session).execute("Food", AccountType.expense).unwrap()
    euro = AddUnit(session).execute("EUR", "Euro", UnitKind.currency).unwrap()
    RecordJournalEntry(session).execute(
        date(2026, 3, 5),
        "r1",
        "Shop",
        [
            LineSpec(food.id, euro.id, Decimal(80), Decimal(1), is_debit=True),
            LineSpec(checking.id, euro.id, Decimal(80), Decimal(1), is_debit=False),
        ],
    ).unwrap()
    deleted_at = datetime(2026, 6, 17)  # noqa: DTZ001 - naive UTC, as stored
    ctx = DbTransactionContext(session)

    @crud_delete
    def delete_entry(ctx: DbTransactionContext) -> Result[JournalEntry, InfrastructureError | LedgerBusy]:
        def op(session: Session) -> JournalEntry:
            entry = session.scalars(select(JournalEntry)).one()
            for row in [entry, *entry.lines]:
                row.deleted_at = deleted_at
            return entry

        return ctx.run(op)

    entry = delete_entry(ctx).unwrap()

    assert [(op.action, op.field) for op in ctx.transaction_steps] == [("delete", None)]
    assert [ctx.take_changes(row) for row in [entry, *session.scalars(select(JournalLine))]] == [{}, {}, {}]


def test_only_updates_carry_values(session_factory: sessionmaker) -> None:
    run_script(session_factory)

    with session_factory() as session:
        operations = list(session.scalars(select(Operation)))

    assert {op.action for op in operations} >= {"create", "update"}
    for op in operations:
        if op.action == "update":
            assert op.field is not None
            assert op.state != op.after_state
        else:
            assert (op.field, op.state, op.after_state) == (None, None, None)


def test_list_operations_shows_each_changed_column_with_its_values(session_factory: sessionmaker) -> None:
    AddAccount(session_factory()).execute("People", AccountType.asset).unwrap()
    AddAccount(session_factory()).execute("Groceries", AccountType.expense).unwrap()
    day = date(2026, 1, 1)
    SetCap(session_factory()).execute("Groceries", Decimal(200), "day 1", day).unwrap()
    SetCap(session_factory()).execute("Groceries", Decimal(250), "day 1", day).unwrap()
    EndCap(session_factory()).execute("Groceries", day).unwrap()

    newest, previous = ListOperations(session_factory()).execute().unwrap()[:2]
    listed = CliRunner().invoke(cli, ["history"], obj=session_factory)

    assert previous.changes == [Change("cap_entries", 1, "update", "amount", Decimal(200), Decimal(250))]
    assert [(c.field, c.after) for c in newest.changes] == [("amount", None), ("rule", None)]
    assert "cap_entries 1: amount 200 → 250\n" in listed.output
    assert "cap_entries 1: amount 250 → -\n" in listed.output
    assert "cap_entries 1: rule day 1 → -\n" in listed.output


@pytest.mark.parametrize(
    ("table", "field", "before", "after", "shown"),
    [
        ("journal_entries", "entry_date", "2026-01-01", "2026-02-01", "2026-01-01 → 2026-02-01"),
        ("classifications", "kind", "category", "transfer", "category → transfer"),
        ("classifications", "corrected", "False", "True", "False → True"),
        ("classifications", "rerun_rule_id", None, "3", "- → 3"),
        ("prices", "price", "10.50000000", "100.00000000", "10.5 → 100"),
    ],
)
def test_list_operations_renders_values_by_their_column_type(
    session_factory: sessionmaker, table: str, field: str, before: str | None, after: str, shown: str
) -> None:
    with session_factory() as session:
        session.add_all([
            OperationGroup(id=1, label="test"),
            Operation(
                group_id=1, entity_type=table, entity_id=4, action="update",
                field=field, state=before, after_state=after,
            ),
        ])
        session.commit()

    listed = CliRunner().invoke(cli, ["history"], obj=session_factory)

    assert listed.output.splitlines()[-1].endswith(f"{table} 4: {field} {shown}"), listed.output
