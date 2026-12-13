"""`ledger-entries set-description`, and recognising an imported entry.

Issue 151. Design `dev/design/edit-and-update.md` §7, §13.1.
"""

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from kohle.db.connection import base
from kohle.domain.domain_errors import ImportedEntryDescription, JournalError
from kohle.domain.models import JournalEntry, Operation, OperationGroup
from kohle.use_cases.edits import Edited
from kohle.use_cases.journal import SetEntryDescription, import_reference, is_imported
from tests.test_rename_account import _groups, _kohle, _ok, _refused, _snapshot
from tests.undo_baseline import run_script

_IMPORTED = "was imported: its description is the bank's and cannot be changed"


def _record(session_factory: sessionmaker, description: str = "Corner shpo") -> int:
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "account", "add", "Groceries")
    _ok(session_factory, "record", "2026-03-05", description, "80", "--from", "Checking", "--to", "Groceries")
    return 1


def _entries(session_factory: sessionmaker) -> dict[int, tuple[str, str]]:
    """Reference and description of every live entry."""
    with session_factory() as session:
        return {
            entry.id: (entry.reference, entry.description)
            for entry in session.scalars(select(JournalEntry).where(JournalEntry.deleted_at.is_(None)))
        }


def _set(session_factory: sessionmaker, entry_id: int, description: str) -> Edited[str]:
    return SetEntryDescription(session_factory()).execute(entry_id, description).unwrap()


@pytest.mark.parametrize("account_id", [1, 12])
@pytest.mark.parametrize("bank_reference", ["T-1001", " a:b ", "0f" * 32])
def test_an_import_reference_is_recognised(account_id: int, bank_reference: str) -> None:
    assert is_imported(import_reference(account_id, bank_reference))


@pytest.mark.parametrize("reference", [uuid4().hex, "0f" * 32, "", ":T-1001", "bank:T-1001"])
def test_other_references_are_not_imported(reference: str) -> None:
    assert not is_imported(reference)


def test_an_edit_is_one_labelled_group_that_changes_only_the_description(session_factory: sessionmaker) -> None:
    entry_id = _record(session_factory)
    before = _snapshot(session_factory)

    edited = _set(session_factory, entry_id, "Corner shop")

    assert edited == Edited("Corner shpo", "Corner shop")
    assert _groups(session_factory)[-1] == "ledger-entries set-description 1: Corner shpo → Corner shop"
    after = _snapshot(session_factory)
    changed = {table for table in before if before[table] != after[table]}
    assert changed == {"journal_entries", "operation_groups", "operations"}
    columns = [column.name for column in base.metadata.tables["journal_entries"].columns]
    ((old_row,), (new_row,)) = before["journal_entries"], after["journal_entries"]
    assert [name for name, old, new in zip(columns, old_row, new_row, strict=True) if old != new] == ["description"]
    with session_factory() as session:
        (op,) = session.scalars(select(Operation).where(Operation.action == "update")).all()
        assert (op.entity_type, op.entity_id, op.field) == ("journal_entries", entry_id, "description")
        assert (op.state, op.after_state) == ("Corner shpo", "Corner shop")


def test_an_edit_undoes_and_redoes(session_factory: sessionmaker) -> None:
    entry_id = _record(session_factory)

    assert _ok(session_factory, "ledger-entries", "set-description", "1", "Corner shop") == "Set the description of entry 1\n"
    _ok(session_factory, "undo")
    assert _entries(session_factory)[entry_id][1] == "Corner shpo"
    _ok(session_factory, "redo")
    assert _entries(session_factory)[entry_id][1] == "Corner shop"


@pytest.mark.parametrize(
    ("description", "stored", "labelled"),
    [
        ("", "", '""'),
        ("  Corner shpo ", "  Corner shpo ", "Corner shpo"),
        ("Corner\nshop", "Corner\nshop", "Corner shop"),
    ],
)
def test_the_description_is_stored_as_typed(
    session_factory: sessionmaker, description: str, stored: str, labelled: str
) -> None:
    entry_id = _record(session_factory)

    _ok(session_factory, "ledger-entries", "set-description", "1", description)

    assert _entries(session_factory)[entry_id][1] == stored
    assert _groups(session_factory)[-1] == f"ledger-entries set-description 1: Corner shpo → {labelled}"


def test_setting_the_current_text_writes_nothing(session_factory: sessionmaker) -> None:
    _record(session_factory)
    listed = _ok(session_factory, "history")
    before = _snapshot(session_factory)

    output = _ok(session_factory, "ledger-entries", "set-description", "1", "Corner shpo")

    assert output == "Entry 1 already has that description; nothing changed\n"
    assert _ok(session_factory, "history") == listed
    assert _snapshot(session_factory) == before


def test_an_unknown_and_an_undone_entry_are_refused(session_factory: sessionmaker) -> None:
    # Undoing an entry replays the lots, which needs the account a migration seeds.
    _ok(session_factory, "account", "add", "People", "--type", "asset")
    entry_id = _record(session_factory)
    assert _refused(session_factory, "ledger-entries", "set-description", "99", "x") == "Error: Entry 99 not found\n"
    _ok(session_factory, "undo")
    before = _snapshot(session_factory)

    res = SetEntryDescription(session_factory()).execute(entry_id, "Corner shop")

    assert isinstance(res.unwrap_err(), JournalError)
    assert str(res.unwrap_err()) == "Entry 1 not found"
    assert _snapshot(session_factory) == before


@pytest.mark.parametrize("argv", [["1"], ["one", "Corner shop"]])
def test_a_missing_or_malformed_argument_is_a_usage_error(session_factory: sessionmaker, argv: list[str]) -> None:
    assert _kohle(session_factory, "ledger-entries", "set-description", *argv).exit_code == 2


def test_every_entry_kohle_made_is_editable_and_every_imported_one_is_refused(
    session_factory: sessionmaker,
) -> None:
    run_script(session_factory)
    entries = _entries(session_factory)
    imported = {entry_id for entry_id, (reference, _) in entries.items() if is_imported(reference)}
    made = {description for entry_id, (_, description) in entries.items() if entry_id not in imported}
    # The script's `record`, `record-split`, and each kind of entry kohle posts itself.
    assert {"salary", "Groceries and gift"} <= made
    prefixes = {"Classify", "Reclassify", "Split", "Unsplit", "Mirror", "Unmirror", "Complete", "Uncomplete"}
    assert prefixes <= {description.partition(":")[0] for description in made}
    # A cash row and a broker trade.
    assert {"Rent March", "Buy DE0005190003"} <= {entries[entry_id][1] for entry_id in imported}

    for entry_id, (_, description) in entries.items():
        if entry_id in imported:
            before = _snapshot(session_factory)
            res = SetEntryDescription(session_factory()).execute(entry_id, "Edited")
            assert isinstance(res.unwrap_err(), ImportedEntryDescription), description
            assert _snapshot(session_factory) == before
            assert _set(session_factory, entry_id, description) == Edited(description, description)
            assert _snapshot(session_factory) == before
        else:
            assert _set(session_factory, entry_id, "Edited") == Edited(description, "Edited"), description

    output = _refused(session_factory, "ledger-entries", "set-description", str(min(imported)), "x")
    assert output == f"Error: Entry {min(imported)} {_IMPORTED}\n"


def test_the_imported_entries_are_those_import_groups_took_from_the_statement(session_factory: sessionmaker) -> None:
    run_script(session_factory)

    with session_factory() as session:
        from_imports = set(
            session.scalars(
                select(Operation.entity_id)
                .join(OperationGroup, Operation.group_id == OperationGroup.id)
                .where(Operation.entity_type == "journal_entries", Operation.action == "create")
                .where(OperationGroup.label.startswith("import "))
            )
        )
        # The table, not the model, so that undone entries are read too.
        table = base.metadata.tables["journal_entries"]
        rows = session.execute(select(table.c.id, table.c.reference, table.c.description)).all()

    # An import that pairs a transfer also posts kohle's own mirror entry in its group.
    mirrors = {row.id for row in rows if row.id in from_imports and row.description.startswith("Mirror: ")}
    assert mirrors
    assert {row.id for row in rows if is_imported(row.reference)} == from_imports - mirrors
