"""Feature-wide guarantees of the undo feature.

Issue 145. Design `dev/design/undo-delete-edit.md` §17.4.
Each runs the undo oracle's script (`tests/undo_baseline.py`), which drives every
command against one ledger.
"""

from collections.abc import Callable
from typing import Any

import pytest
from click.testing import CliRunner
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from kohle.app.cli.cli import cli
from kohle.core.result import Result
from kohle.db.connection import base
from kohle.domain.models import Operation, OperationGroup
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import DbTransaction
from kohle.services.revert_services import set_columns_service
from kohle.use_cases import operations, settings
from tests.cli_tree import command_path, walk
from tests.test_live_rows import _GHOSTS, _SOFT_DELETABLE
from tests.test_reader import _WRITE_ARGV
from tests.undo_baseline import BASELINE, run_script

_TRAIL = {"operation_groups", "operations"}
# The edit commands, run on the oracle's ledger after its script: the oracle
# itself is frozen (tests/undo_baseline.py).
_EDIT_SCRIPT: list[list[str]] = [
    ["account", "rename", "Nest", "Nest egg"],
    ["account", "set-iban", "Nest egg", "DE02120300000000202051"],
    # A parent of its own: every account of the script has postings or a rule.
    ["account", "add", "Vault", "--type", "asset"],
    ["account", "move", "Nest egg", "Vault"],
    ["unit", "rename", "X1", "Renamed thing"],
    ["split-group", "rename", "Trip", "Lisbon 2026"],
    # The script's `record` of "dinner".
    ["ledger-entries", "set-description", "9", "Dinner with friends"],
    # The oracle script has no payday write until 186.
    ["payday", "set", "--from", "start", "last workday"],
]


def _kohle(session_factory: sessionmaker, *args: str):
    return CliRunner().invoke(cli, list(args), obj=session_factory)


def _newest_group(session_factory: sessionmaker) -> int:
    with session_factory() as session:
        return session.scalar(select(func.coalesce(func.max(OperationGroup.id), 0))) or 0


def _rows(session_factory: sessionmaker, *, live_only: bool) -> dict[str, list[tuple]]:
    """Every row of every table, or every live row of every table but the
    trail's, in id order."""
    with session_factory() as session:
        found = {}
        for table in base.metadata.sorted_tables:
            query = select(table).order_by(table.c.id)
            if live_only:
                if table.name in _TRAIL:
                    continue
                if "deleted_at" in table.c:
                    query = query.where(table.c.deleted_at.is_(None))
            found[table.name] = [tuple(row) for row in session.execute(query)]
        return found


def test_a_ledger_where_nothing_was_undone_prints_what_it_printed_before(session_factory: sessionmaker) -> None:
    assert run_script(session_factory) == BASELINE.read_text()


@pytest.fixture
def settable(monkeypatch: pytest.MonkeyPatch) -> None:
    """The registry is empty, so the script's `setting set` is refused; registering its key lets it write."""
    monkeypatch.setitem(settings.SETTINGS, "colour", Result.ok)


def test_undo_then_redo_restores_every_live_row_after_every_write_command(
    session_factory: sessionmaker, settable: None
) -> None:
    exercised: set[str] = set()
    newest = 0

    def after(args: list[str], exit_code: int) -> None:
        nonlocal newest
        written = _newest_group(session_factory)
        first, newest = newest, written
        if not walk(args)[0].writes or exit_code != 0 or written == first:
            return
        assert written == first + 1, f"{args} wrote {written - first} groups"
        expected = _rows(session_factory, live_only=True)

        undone = _kohle(session_factory, "undo", str(written))
        assert undone.exit_code == 0, f"{args}: {undone.output}"
        assert _rows(session_factory, live_only=True) != expected, f"{args}: undo changed no live row"
        redone = _kohle(session_factory, "redo")
        assert redone.exit_code == 0, f"{args}: {redone.output}"

        restored = _rows(session_factory, live_only=True)
        for table, rows in expected.items():
            assert restored[table] == rows, f"{args}: {table} differs after undo and redo"
        exercised.add(command_path(args))
        newest = _newest_group(session_factory)

    run_script(session_factory, after)
    for args in _EDIT_SCRIPT:
        result = _kohle(session_factory, *args)
        assert result.exit_code == 0, f"{args}: {result.output}"
        after(args, result.exit_code)

    assert exercised == set(_WRITE_ARGV) - {"init", "migrate", "undo", "redo"}
    with session_factory() as session:
        recorded = set(session.scalars(select(Operation.entity_type).distinct()))
    # A line is recorded with its entry (design §3.2), so it has no operation of its own.
    assert recorded == {table.name for table in base.metadata.sorted_tables} - _TRAIL - {"journal_lines"}


def _failing_on_the_second_call(service: Callable[..., Any]) -> tuple[Callable[..., Any], list[int]]:
    calls: list[int] = []

    def crashing(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("disk gone")
        return service(*args, **kwargs)

    return crashing, calls


def _revert(session_factory: sessionmaker, direction: str, group: int) -> Any:
    return _kohle(session_factory, *(["undo", str(group)] if direction == "undo" else ["redo"]))


def _assert_a_crash_changes_nothing(
    session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch, service: str, direction: str, group: int
) -> None:
    """Make `service` fail on its second call during the revert of `group`, and
    check that the ledger and its group count are as before. For a redo, `group`
    is undone first."""
    if direction == "redo":
        assert _kohle(session_factory, "undo", str(group)).exit_code == 0
    before = _rows(session_factory, live_only=False)
    groups = _newest_group(session_factory)

    crashing, calls = _failing_on_the_second_call(getattr(operations, service))
    with monkeypatch.context() as patched:
        patched.setattr(operations, service, crashing)
        result = _revert(session_factory, direction, group)

    assert len(calls) == 2, f"the {direction} made {len(calls)} {service} calls, not two"
    assert result.exit_code == 1
    assert "disk gone" in result.output
    assert _rows(session_factory, live_only=False) == before
    assert _newest_group(session_factory) == groups
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(OperationGroup)) == groups
    # Nothing is left half-done, so the revert still works.
    assert _revert(session_factory, direction, group).exit_code == 0


@pytest.mark.parametrize(("direction", "service"), [("undo", "soft_delete_row_service"), ("redo", "restore_row_service")])
def test_a_crash_part_way_through_reverting_an_import_changes_nothing(
    session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch, direction: str, service: str
) -> None:
    checked = False

    def after(args: list[str], exit_code: int) -> None:
        nonlocal checked
        if checked or args[:3] != ["import", "kohle-deutsche-bank", "Checking"] or exit_code != 0:
            return
        checked = True
        _assert_a_crash_changes_nothing(session_factory, monkeypatch, service, direction, _newest_group(session_factory))

    run_script(session_factory, after)

    assert checked


@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_a_crash_part_way_through_reverting_two_updates_changes_nothing(
    session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch, direction: str
) -> None:
    # No command of the script updates two rows in one group, so one is written here.
    def two_updates(ctx: DbTransactionContext) -> Result[None, Exception]:
        ctx.label = "two updates"
        for row_id, state in ((1, "DE-HB"), (2, "DE-BE")):
            written = set_columns_service(ctx, "calendar_entries", row_id, {"code": state})
            if written.is_err:
                return Result.err(written.unwrap_err())
        return Result.ok(None)

    run_script(session_factory)
    with session_factory() as session:
        DbTransaction[None, Exception](session).execute(two_updates).unwrap()

    _assert_a_crash_changes_nothing(
        session_factory, monkeypatch, "set_columns_service", direction, _newest_group(session_factory)
    )


def test_the_read_guard_twins_every_soft_deletable_table() -> None:
    assert set(_GHOSTS) == {model.__tablename__ for model in _SOFT_DELETABLE}
