"""Group labels, the not-undoable mark and `list-operations` (issue 137). Design undo-delete-edit §2, §4, §9.1."""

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
from kohle.domain.models import AccountType, Operation, OperationGroup, UnitKind
from kohle.use_cases import settings
from kohle.use_cases.accounts import AddAccount
from kohle.use_cases.journal import RecordJournalEntry
from kohle.use_cases.operations import ListOperations
from kohle.use_cases.posting import LineSpec
from kohle.use_cases.settings import SetSettings
from kohle.use_cases.units import AddUnit
from tests.undo_baseline import run_script

# One label per group the oracle script writes, in order: it drives every
# command that writes except init, migrate and set-setting.
SCRIPT_LABELS = [
    "add-account Checking",
    "add-account Depot",
    "add-account Salary",
    "add-account Groceries",
    "add-account Rent",
    "add-account People",
    "add-account Alice",
    "add-account Savings",
    "add-account Holiday",
    "add-unit EUR",
    "add-unit X1",
    "add-unit X2",
    "add-unit X3",
    "add-unit DE0005190003",
    "move-state start BY",
    "move-state 2026-03-01 NW",
    "record 2026-01-02 salary 3000",
    "record 2026-01-03 rent 900",
    "record 2026-01-10 buy X1 10",
    "record 2026-02-10 buy X1 again 5",
    "record 2026-02-12 buy X2 8",
    "record 2026-02-14 buy X3 3",
    "record 2026-04-01 sell X1 6",
    "record-split 2026-03-05 Groceries and gift (3 lines)",
    "record 2026-03-06 dinner 45.5",
    "add-group Trip",
    "set-cap Groceries 100 from 2026-01-01",
    "set-cap Rent 950 from 2026-01-01",
    "end-cap Rent from 2026-05-01",
    "set-sampling-rules mid-month: day 10; salary: last workday",
    "set-sampling-rules mid-month: day 15; salary: last workday",
    "import-statement Checking (4 entries)",
    "import-statement Checking, Depot (3 entries)",
    "apply-rules (1 added, 0 retired, 0 changed)",
    "classify-rules (1 lines)",
    "reclassify 10 → Rent",
    "split-line 11 (1 shares)",
    "unsplit-line 11",
    "set-price-source X1 file X1",
    "set-price-source X2 file X2",
    "fetch-prices (2 closes)",
    "add-account Nest",
    "add-account IndianBank",
    "add-unit INR",
    "apply-rules (2 added, 0 retired, 0 changed)",
    # edit-rules shares apply-rules' use case, and so its label.
    "apply-rules (1 added, 0 retired, 0 changed)",
    "import-statement Checking (3 entries)",
    "import-statement Nest (2 entries)",
    "import-statement Checking (3 entries)",
    "import-statement Nest (1 entries)",
    "join-transfer 30 → 27",
    "unjoin-transfer 30",
    "complete-remittance 28 (9000 INR)",
    "uncomplete-remittance 28",
    "complete-remittance 28 (90000 INR)",
    "complete-remittance 29 (90000 INR)",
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

    assert _groups(session_factory) == [("set-setting colour=red", True, None)]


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
    write_init_toml('state = "BW"\n')
    assert run_init().exit_code == 0

    listed = CliRunner().invoke(cli, ["list-operations"])

    (row,) = [line.split() for line in listed.output.splitlines()[2:]]
    assert row[3:] == ["init", "not", "undoable", "state_entries", "1", "created"]


def test_list_operations_shows_each_groups_columns_once_with_local_time_and_undo_status(
    session_factory: sessionmaker,
) -> None:
    noon = datetime(2026, 6, 17, 12, 0)  # noqa: DTZ001 - naive UTC, as stored
    with session_factory() as session:
        session.add_all([
            OperationGroup(id=1, created_at=noon, undoable=False),
            OperationGroup(id=2, created_at=noon, label="add-account Checking"),
            OperationGroup(id=3, created_at=noon, label="undo 2: add-account Checking", undoes_group_id=2),
            Operation(group_id=1, entity_type="settings", entity_id=7, action="update"),
            Operation(group_id=2, entity_type="units", entity_id=1, action="create"),
            Operation(group_id=2, entity_type="accounts", entity_id=1, action="create"),
            Operation(group_id=3, entity_type="accounts", entity_id=1, action="delete"),
        ])
        session.commit()

    # Any instant will do: the ZoneInfo is what sets the local timezone.
    with time_machine.travel(datetime(2026, 6, 17, tzinfo=ZoneInfo("Asia/Kolkata")), tick=False):
        result = CliRunner().invoke(cli, ["list-operations"], obj=session_factory)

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
        ["3", "2026-06-17 17:30", "undo 2: add-account Checking", "", "accounts 1 deleted"],
        ["2", "2026-06-17 17:30", "add-account Checking", "undone by 3", "units 1 created"],
        ["", "", "", "", "accounts 1 created"],
        ["1", "2026-06-17 17:30", "", "not undoable", "settings 7 updated"],
    ]


def test_list_operations_on_an_empty_trail(session_factory: sessionmaker) -> None:
    result = CliRunner().invoke(cli, ["list-operations"], obj=session_factory)

    assert result.output == "No operations\n"


def test_a_group_committed_now_carries_the_time_it_was_written(session_factory: sessionmaker) -> None:
    with time_machine.travel(datetime(2026, 6, 17, 9, tzinfo=UTC), tick=False):
        AddAccount(session_factory()).execute("Checking", AccountType.asset).unwrap()

    (group,) = ListOperations(session_factory()).execute().unwrap()
    assert group.created_at == datetime(2026, 6, 17, 9)  # noqa: DTZ001 - naive UTC, as stored
