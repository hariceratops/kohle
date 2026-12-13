"""Feature-wide guarantees of the TUI feature.

Issue 161. Design §8.3 and §8.4."""

from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import time_machine
from click.testing import CliRunner
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker
from textual.pilot import Pilot

from kohle.app.cli.cli import cli as kohle_cli
from kohle.app.tui.tui import KohleApp, startup
from kohle.db.connection import base
from kohle.domain.domain_errors import DeviceIsReader
from kohle.domain.models import Account, AccountType, OperationGroup
from kohle.infrastructure.uow import UnitOfWork
from kohle.use_cases.accounts import PEOPLE_ROOT
from tests.oracle_blocks import without_list_operations
from tests.test_tui_edits import _goto
from tests.test_tui_import import _cash, _FakePlugin, _import, _plugins, _submit
from tests.tui_helpers import cli, drive, status, table, table_rows, until
from tests.tui_wiring_baseline import BASELINE, run_script

TODAY = date(2026, 3, 30)
Driver = Callable[[Pilot, KohleApp, Callable[[], None]], Awaitable[None]]


@pytest.fixture
def ledger(session_factory) -> sessionmaker:
    with session_factory() as session:
        session.add(Account(name=PEOPLE_ROOT, type=AccountType.asset))
        session.commit()
    assert cli(["account", "add", "Checking", "--type", "asset"], session_factory).exit_code == 0
    assert cli(["account", "add", "Groceris", "--type", "expense"], session_factory).exit_code == 0
    for day, description in (("2026-03-05", "market"), ("2026-03-10", "bakery")):
        result = cli(["record", day, description, "12.50", "--from", "Checking", "--to", "Groceris"], session_factory)
        assert result.exit_code == 0, result.output
    return session_factory


def _app(factory: sessionmaker, reader: DeviceIsReader | None = None) -> KohleApp:
    return KohleApp(factory, Path("test.db"), reader)


def _snapshot(factory: sessionmaker) -> dict[str, list[tuple[Any, ...]]]:
    """Every row of every table, the operation trail included."""
    with factory() as session:
        return {
            table.name: [tuple(row) for row in session.execute(select(table).order_by(*table.primary_key.columns))]
            for table in base.metadata.sorted_tables
        }


def _group_count(factory: sessionmaker) -> int:
    with factory() as session:
        return session.scalar(select(func.count()).select_from(OperationGroup)) or 0


def _list_operations(factory: sessionmaker) -> str:
    return cli(["list-operations"], factory).output


def test_cli_output_matches_the_baseline(session_factory) -> None:
    assert without_list_operations(run_script(session_factory)) == without_list_operations(BASELINE.read_text())


@pytest.mark.parametrize("write", ["import", "rename", "undo"])
def test_crash_mid_write_leaves_the_ledger_unchanged(
    ledger, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, write: str
) -> None:
    _plugins(monkeypatch, {"fake": _FakePlugin([_cash("C-1")])})
    app = _app(ledger)
    before = _snapshot(ledger)
    groups = _group_count(ledger)
    real_commit = Session.commit

    def crashing_commit(self: Session) -> None:
        # Only a write has recorded its group by now, so reads still commit.
        if (self.scalar(select(func.count()).select_from(OperationGroup)) or 0) > groups:
            self.flush()
            raise RuntimeError("disk gone")
        real_commit(self)

    async def scenario(pilot: Pilot) -> None:
        monkeypatch.setattr(Session, "commit", crashing_commit)
        if write == "import":
            await _import(pilot, app, "Checking", str(tmp_path / "s.csv"))
        elif write == "rename":
            await _goto(pilot, app, "Groceris")
            await pilot.press("e", "ctrl+u", *"Groceries", "enter")
            await pilot.pause()
        else:
            await pilot.press("u")
            await pilot.pause()
        assert "disk gone" in status(app)
        assert app.is_running
        monkeypatch.setattr(Session, "commit", real_commit)
        await pilot.press("r")
        await pilot.pause()
        assert "Groceris" in [row[0].strip(" ▾▸") for row in table_rows(app, "accounts")]

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)

    assert _snapshot(ledger) == before
    assert _group_count(ledger) == groups


async def _import_driver(pilot: Pilot, app: KohleApp, arm: Callable[[], None]) -> None:
    await pilot.press("i")
    await pilot.pause()
    arm()
    await _submit(pilot, app, "Checking", str(Path("s.csv")))


async def _edit_account(pilot: Pilot, app: KohleApp, arm: Callable[[], None], column: int, key: str = "e") -> None:
    await _goto(pilot, app, "Groceris", column)
    arm()
    await pilot.press(key)
    await pilot.pause()


async def _edit_description(pilot: Pilot, app: KohleApp, arm: Callable[[], None]) -> None:
    await _goto(pilot, app, "Checking")
    await until(pilot, lambda: bool(table_rows(app, "accounts", 1)))
    await pilot.press("l")
    arm()
    await pilot.press("e")
    await pilot.pause()


async def _press(pilot: Pilot, key: str, arm: Callable[[], None]) -> None:
    arm()
    await pilot.press(key)
    await pilot.pause()


# Each write use case the TUI reaches, with the keys that drive it. The structural guard keeps
# this exactly the set of write use cases the TUI and the import orchestration name.
WRITE_DRIVERS: dict[str, Driver] = {
    "ImportStatement": _import_driver,
    "Undo": lambda pilot, app, arm: _press(pilot, "u", arm),
    "Redo": lambda pilot, app, arm: _press(pilot, "ctrl+r", arm),
    "RenameAccount": lambda pilot, app, arm: _edit_account(pilot, app, arm, 0),
    "SetAccountIban": lambda pilot, app, arm: _edit_account(pilot, app, arm, 1),
    "MoveAccount": lambda pilot, app, arm: _edit_account(pilot, app, arm, 0, "m"),
    "SetEntryDescription": _edit_description,
}


@pytest.mark.parametrize("name", sorted(WRITE_DRIVERS))
def test_every_write_action_is_refused_on_a_reader_device(
    ledger, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    plugin = _FakePlugin([_cash("C-1")])
    _plugins(monkeypatch, {"fake": plugin})
    reader = DeviceIsReader(Path("config.toml"))
    app = _app(ledger, reader)
    before = _snapshot(ledger)
    constructed: list[str] = []
    real_init = UnitOfWork.__init__

    def recording_init(self: UnitOfWork[Any, Any], session: Session) -> None:
        constructed.append(type(self).__name__)
        real_init(self, session)

    async def scenario(pilot: Pilot) -> None:
        def arm() -> None:
            constructed.clear()
            monkeypatch.setattr(UnitOfWork, "__init__", recording_init)

        await WRITE_DRIVERS[name](pilot, app, arm)
        assert status(app) == str(reader)
        assert not table(app, "accounts").busy
        assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)

    assert constructed == []
    assert plugin.calls == 0
    assert _snapshot(ledger) == before


def test_smoke_start_import_edit_undo(
    write_init_toml, run_init, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write_init_toml('state = "BW"\n')
    assert run_init().exit_code == 0
    add = CliRunner().invoke(kohle_cli, ["account", "add", "Checking", "--type", "asset"])
    assert add.exit_code == 0, add.output
    _plugins(monkeypatch, {"fake": _FakePlugin([_cash("C-1")])})
    app = startup().unwrap()

    def names() -> list[str]:
        return [row[0].strip(" ▾▸") for row in table_rows(app, "accounts")]

    async def scenario(pilot: Pilot) -> None:
        assert names() == ["Assets", "Checking", "People"]
        await _import(pilot, app, "Checking", str(tmp_path / "s.csv"))
        assert status(app) == "Import succeeded, 1 entries imported"
        await pilot.press("1")
        await pilot.pause()
        await _goto(pilot, app, "Checking")
        await pilot.press("e", "ctrl+u", *"Current", "enter")
        await pilot.pause()
        assert "Current" in names()
        await pilot.press("u")
        await pilot.pause()
        assert "Checking" in names() and "Current" not in names()

    drive(app, scenario)

    listed = CliRunner().invoke(kohle_cli, ["account", "list"])
    assert "Checking" in listed.output and "Current" not in listed.output
    assert "undo" in CliRunner().invoke(kohle_cli, ["list-operations"]).output


def test_browsing_every_screen_writes_no_group(ledger, monkeypatch: pytest.MonkeyPatch) -> None:
    _plugins(monkeypatch, {"fake": _FakePlugin([])})
    app = _app(ledger)
    before = _list_operations(ledger)
    snapshot = _snapshot(ledger)

    async def scenario(pilot: Pilot) -> None:
        for key in "12345":
            await pilot.press(key)
            await pilot.pause()
            await pilot.press("r")
            await pilot.pause()
        await pilot.press("i", "escape", "t", "escape")
        await pilot.pause()
        await pilot.press("1")
        await _goto(pilot, app, "Checking")
        await pilot.press("l", "h", *"jjjj")
        await pilot.pause()
        await pilot.press("right_square_bracket", "left_square_bracket", "slash", *"mar", "enter", "escape")
        await pilot.pause()
        assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)

    assert _list_operations(ledger) == before
    assert _snapshot(ledger) == snapshot
