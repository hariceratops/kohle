"""`unit rename` and `kohle-cli split-group rename`.

Issue 147. Design `dev/design/edit-and-update.md` §6, §13.1.
"""

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from kohle.domain.domain_errors import (
    DuplicateSplitGroup,
    SplitGroupIdNotFound,
    UnitIdNotFound,
)
from kohle.domain.models import Operation, SplitGroup, Unit, UnitKind
from kohle.use_cases.edits import Edited
from kohle.use_cases.splitting import AddSplitGroup, FindSplitGroupId, RenameSplitGroup
from kohle.use_cases.units import AddUnit, FindUnitId, RenameUnit
from tests.test_rename_account import _groups, _kohle, _ok, _refused, _snapshot

STATEMENT = Path(__file__).parent.parent / "docs" / "examples" / "statement.csv"


def _add_unit(session_factory: sessionmaker, identifier: str, name: str) -> int:
    return AddUnit(session_factory()).execute(identifier, name, UnitKind.security).unwrap().id


def _add_group(session_factory: sessionmaker, name: str) -> int:
    return AddSplitGroup(session_factory()).execute(name).unwrap().id


def _units(session_factory: sessionmaker) -> list[tuple[str, UnitKind, str]]:
    with session_factory() as session:
        return [(u.identifier, u.kind, u.name) for u in session.scalars(select(Unit).order_by(Unit.id))]


def _group_names(session_factory: sessionmaker) -> set[str]:
    with session_factory() as session:
        return set(session.scalars(select(SplitGroup.name).where(SplitGroup.deleted_at.is_(None))))


def _updates(session_factory: sessionmaker) -> list[tuple]:
    with session_factory() as session:
        return [
            (op.entity_type, op.entity_id, op.field, op.state, op.after_state)
            for op in session.scalars(select(Operation).where(Operation.action == "update"))
        ]


def test_a_unit_rename_is_one_labelled_group_and_leaves_identifier_and_kind(
    session_factory: sessionmaker,
) -> None:
    unit_id = _add_unit(session_factory, "ACME", "Acme Global Equity")

    edited = RenameUnit(session_factory()).execute(unit_id, "  Acme World Equity ").unwrap()

    assert edited == Edited("Acme Global Equity", "Acme World Equity")
    assert _units(session_factory) == [("ACME", UnitKind.security, "Acme World Equity")]
    assert _groups(session_factory) == [
        "unit add ACME",
        "unit rename ACME: Acme Global Equity → Acme World Equity",
    ]
    assert _updates(session_factory) == [("units", unit_id, "name", "Acme Global Equity", "Acme World Equity")]


def test_list_units_follows_a_rename_and_its_undo_and_redo(session_factory: sessionmaker) -> None:
    _add_unit(session_factory, "ACME", "Acme Global Equity")

    assert _ok(session_factory, "unit", "rename", "ACME", "Acme World Equity") == (
        "Renamed unit ACME to Acme World Equity\n"
    )
    assert _ok(session_factory, "unit", "list") == "1: ACME (security) Acme World Equity\n"
    _ok(session_factory, "undo")
    assert _ok(session_factory, "unit", "list") == "1: ACME (security) Acme Global Equity\n"
    _ok(session_factory, "redo")
    assert _ok(session_factory, "unit", "list") == "1: ACME (security) Acme World Equity\n"


@pytest.mark.parametrize("name", ["", "   "])
def test_an_empty_unit_name_falls_back_to_the_identifier(session_factory: sessionmaker, name: str) -> None:
    _add_unit(session_factory, "ACME", "Acme Global Equity")

    assert _ok(session_factory, "unit", "rename", "ACME", name) == "Renamed unit ACME to ACME\n"
    assert _units(session_factory) == [("ACME", UnitKind.security, "ACME")]


@pytest.mark.parametrize(
    ("current", "new"),
    [("Acme", "Acme"), ("Acme", "  Acme "), ("ACME", "")],
)
def test_renaming_a_unit_to_its_current_name_writes_nothing(
    session_factory: sessionmaker, current: str, new: str
) -> None:
    _add_unit(session_factory, "ACME", current)
    listed = _ok(session_factory, "history")
    before = _snapshot(session_factory)

    output = _ok(session_factory, "unit", "rename", "ACME", new)

    assert output == f"Unit ACME is already named {current}; nothing changed\n"
    assert _ok(session_factory, "history") == listed
    assert _snapshot(session_factory) == before


def test_two_units_may_share_a_name(session_factory: sessionmaker) -> None:
    _add_unit(session_factory, "ACME", "Acme")
    _add_unit(session_factory, "OTHR", "Other")

    _ok(session_factory, "unit", "rename", "OTHR", "Acme")

    assert [name for _, _, name in _units(session_factory)] == ["Acme", "Acme"]


def test_a_unit_lookup_miss_and_a_stale_id_are_refused(session_factory: sessionmaker) -> None:
    assert _refused(session_factory, "unit", "rename", "ACME", "Acme") == "Error: Unit ACME not found\n"
    _add_unit(session_factory, "ACME", "Acme")
    unit_id = FindUnitId(session_factory()).execute("ACME").unwrap()
    _ok(session_factory, "undo")
    before = _snapshot(session_factory)

    res = RenameUnit(session_factory()).execute(unit_id, "Acme World")

    assert isinstance(res.unwrap_err(), UnitIdNotFound)
    assert _snapshot(session_factory) == before


def test_a_group_rename_is_one_labelled_group_with_one_update(session_factory: sessionmaker) -> None:
    group_id = _add_group(session_factory, "Trip")

    edited = RenameSplitGroup(session_factory()).execute(group_id, "  Lisbon 2026 ").unwrap()

    assert edited == Edited("Trip", "Lisbon 2026")
    assert _group_names(session_factory) == {"Lisbon 2026"}
    assert _groups(session_factory) == ["split-group add Trip", "split-group rename Trip → Lisbon 2026"]
    assert _updates(session_factory) == [("split_groups", group_id, "name", "Trip", "Lisbon 2026")]


def test_split_line_and_settle_up_find_the_group_by_its_new_name(session_factory: sessionmaker) -> None:
    _ok(session_factory, "account", "add", "People", "--type", "asset")
    _ok(session_factory, "account", "add", "Checking", "--type", "asset")
    _ok(session_factory, "import", "kohle-deutsche-bank", "Checking", str(STATEMENT))
    _ok(session_factory, "account", "add", "Jonas", "--type", "asset", "--parent", "People")
    _ok(session_factory, "split-group", "add", "Trip")
    _ok(session_factory, "ledger-entries", "split", "4", "--mine", "32", "--share", "Jonas:32", "--group", "Trip")
    settled = _ok(session_factory, "report", "settle-up", "--group", "Trip")

    assert _ok(session_factory, "split-group", "rename", "Trip", "Lisbon") == "Renamed group Trip to Lisbon\n"

    assert _ok(session_factory, "report", "settle-up", "--group", "Lisbon") == settled
    _refused(session_factory, "report", "settle-up", "--group", "Trip")
    _refused(session_factory, "ledger-entries", "split", "3", "--mine", "10.45", "--share", "Jonas:11", "--group", "Trip")
    _ok(session_factory, "ledger-entries", "split", "3", "--mine", "10.45", "--share", "Jonas:11", "--group", "Lisbon")


def test_a_group_rename_undoes_and_redoes(session_factory: sessionmaker) -> None:
    _add_group(session_factory, "Trip")
    _ok(session_factory, "split-group", "rename", "Trip", "Lisbon")

    _ok(session_factory, "undo")
    assert _group_names(session_factory) == {"Trip"}
    _ok(session_factory, "redo")
    assert _group_names(session_factory) == {"Lisbon"}


@pytest.mark.parametrize("name", ["Trip", "  Trip "])
def test_renaming_a_group_to_its_current_name_writes_nothing(session_factory: sessionmaker, name: str) -> None:
    _add_group(session_factory, "Trip")
    listed = _ok(session_factory, "history")
    before = _snapshot(session_factory)

    output = _ok(session_factory, "split-group", "rename", "Trip", name)

    assert output == "Group Trip already has that name; nothing changed\n"
    assert _ok(session_factory, "history") == listed
    assert _snapshot(session_factory) == before


@pytest.mark.parametrize("name", ["", "   "])
def test_an_empty_group_name_is_refused(session_factory: sessionmaker, name: str) -> None:
    _add_group(session_factory, "Trip")

    assert _refused(session_factory, "split-group", "rename", "Trip", name) == "Error: Split group name cannot be empty\n"


def test_a_group_name_held_by_another_group_is_refused(session_factory: sessionmaker) -> None:
    group_id = _add_group(session_factory, "Trip")
    _add_group(session_factory, "Flat")

    assert _refused(session_factory, "split-group", "rename", "Trip", " Flat ") == "Error: Split group Flat already exists\n"
    res = RenameSplitGroup(session_factory()).execute(group_id, "Flat")
    assert isinstance(res.unwrap_err(), DuplicateSplitGroup)


def test_a_group_lookup_miss_and_a_stale_id_are_refused(session_factory: sessionmaker) -> None:
    assert _refused(session_factory, "split-group", "rename", "Trip", "Flat") == "Error: Split group 'Trip' not found\n"
    _add_group(session_factory, "Trip")
    group_id = FindSplitGroupId(session_factory()).execute("Trip").unwrap()
    _ok(session_factory, "undo")
    before = _snapshot(session_factory)

    res = RenameSplitGroup(session_factory()).execute(group_id, "Flat")

    assert isinstance(res.unwrap_err(), SplitGroupIdNotFound)
    assert _snapshot(session_factory) == before


def test_undoing_a_group_rename_is_refused_once_the_old_name_is_taken(session_factory: sessionmaker) -> None:
    _add_group(session_factory, "Trip")
    _ok(session_factory, "split-group", "rename", "Trip", "Lisbon")
    _add_group(session_factory, "Trip")

    output = _refused(session_factory, "undo", "2")

    assert "holds the same unique key" in output
    assert "group 3 (split-group add Trip)" in output


@pytest.mark.parametrize("command", [["unit", "rename"], ["split-group", "rename"]])
def test_a_missing_argument_is_a_usage_error(session_factory: sessionmaker, command: list[str]) -> None:
    assert _kohle(session_factory, *command, "Trip").exit_code == 2
