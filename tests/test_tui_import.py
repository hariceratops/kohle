"""Import form.

Issue 157."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from textual.widgets import Button, Input, Select

from kohle.app.tui.tui import KohleApp
from kohle.core.result import Result
from kohle.db.connection import base
from kohle.domain.domain_errors import DeviceIsReader
from kohle.domain.models import Account, AccountType, JournalEntry
from kohle.plugin.importer_plugin import (
    CashRow,
    ImportError,
    StatementImporterPlugin,
    StatementRow,
)
from kohle.use_cases.accounts import AddAccount, ListAccount
from kohle.use_cases.operations import ListOperations
from tests.pre_feature_baseline import FIXTURES
from tests.tui_helpers import cli, drive, status

BANK = str(FIXTURES / "deutsche_bank_statement.csv")


class _Unreadable(ImportError):
    def __str__(self) -> str:
        return "cannot make sense of this file"


class _FakePlugin(StatementImporterPlugin):
    def __init__(self, rows: list[StatementRow] | None) -> None:
        self.rows = rows
        self.calls = 0

    @property
    def name(self) -> str:
        return "fake"

    def import_statement(self, statement_path: str) -> Result[list[StatementRow], ImportError]:
        self.calls += 1
        if self.rows is None:
            return Result.err(_Unreadable())
        return Result.ok(self.rows)


def _cash(reference: str) -> CashRow:
    return CashRow(
        entry_date=date(2026, 3, 3),
        reference=reference,
        description="Gift",
        amount=Decimal(5),
        counterparty_name=None,
        counterparty_iban=None,
    )


def _ledger() -> sessionmaker:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed(factory: sessionmaker) -> None:
    AddAccount(factory()).execute("Checking", AccountType.asset).unwrap()


def _app(factory: sessionmaker, reader: DeviceIsReader | None = None) -> KohleApp:
    return KohleApp(factory, Path("test.db"), reader)


def _state(factory: sessionmaker) -> tuple[int, int, int]:
    with factory() as session:
        entries = session.scalar(select(func.count()).select_from(JournalEntry))
        accounts = session.scalar(select(func.count()).select_from(Account))
    return entries, accounts, len(ListOperations(factory()).execute().unwrap())


async def _import(pilot, app: KohleApp, cash: str, path: str, instrument: str = "") -> None:
    await pilot.press("5")
    await pilot.pause()
    view = app.shell.current_view()
    view.query_one("#import-cash", Input).value = cash
    view.query_one("#import-instrument", Input).value = instrument
    view.query_one("#import-file", Input).value = path
    await pilot.click("#import-button")
    await pilot.pause()


def _plugins(monkeypatch: pytest.MonkeyPatch, plugins: dict[str, StatementImporterPlugin]) -> None:
    monkeypatch.setattr("kohle.app.tui.views.import_statement.load_plugins", lambda: plugins)


def test_import_writes_what_the_cli_writes(session_factory) -> None:
    _seed(session_factory)
    copy = _ledger()
    _seed(copy)
    before = _state(session_factory)
    result = cli(["import-statement", "kohle-deutsche-bank", "Checking", BANK], copy)
    assert result.exit_code == 0, result.output
    app = _app(session_factory)

    async def scenario(pilot) -> None:
        await _import(pilot, app, "Checking", BANK)
        assert status(app) == "Import succeeded, 4 entries imported"
        assert app.shell.current_view().query_one("#import-file", Input).value == ""
        assert app.shell.current_view().query_one("#import-cash", Input).value == "Checking"

    drive(app, scenario)

    entries, accounts, groups = _state(session_factory)
    assert (entries, groups) == (before[0] + 4, before[2] + 1)
    assert _state(copy) == (entries, accounts, groups)
    names = [row.name for row in ListAccount(session_factory()).execute().unwrap()]
    assert names == [row.name for row in ListAccount(copy()).execute().unwrap()]
    for name in names:
        args = ["entries-in-period", name, "2026-01-01", "2026-12-31"]
        assert cli(args, session_factory).output == cli(args, copy).output


def test_a_broker_file_takes_the_instrument_account(session_factory) -> None:
    _seed(session_factory)
    AddAccount(session_factory()).execute("Depot", AccountType.asset).unwrap()
    cli(["add-unit", "DE0005190003", "Broker thing", "--kind", "security"], session_factory)
    broker = str(FIXTURES / "simple_broker.csv")
    app = _app(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("5")
        await pilot.pause()
        view = app.shell.current_view()
        view.query_one("#import-plugin", Select).value = "kohle-simple-broker"
        await _import_after_select(pilot, app, "Checking", broker, "")
        assert "instrument account" in status(app)
        before = _state(session_factory)
        await _import_after_select(pilot, app, "Checking", broker, "Depot")
        assert status(app) == "Import succeeded, 3 entries imported"
        assert _state(session_factory)[0] == before[0] + 3

    drive(app, scenario)


async def _import_after_select(pilot, app: KohleApp, cash: str, path: str, instrument: str) -> None:
    view = app.shell.current_view()
    view.query_one("#import-cash", Input).value = cash
    view.query_one("#import-instrument", Input).value = instrument
    view.query_one("#import-file", Input).value = path
    view.query_one("#import-file", Input).focus()
    await pilot.press("enter")
    await pilot.pause()


def _cli_error(factory: sessionmaker, monkeypatch: pytest.MonkeyPatch, plugin, cash: str, path: str) -> str:
    monkeypatch.setattr("kohle.app.cli.cli.load_plugins", lambda: {"fake": plugin})
    result = cli(["import-statement", "fake", cash, path], factory)
    assert result.exit_code != 0
    return result.output.removeprefix("Error: ").strip()


def test_each_import_failure_writes_nothing(session_factory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _seed(session_factory)
    copy = _ledger()
    _seed(copy)
    present = tmp_path / "statement.csv"
    present.write_text("")
    garbage = tmp_path / "garbage.csv"
    garbage.write_text("not a statement\n")
    duplicates = _FakePlugin([_cash("D-1"), _cash("D-1")])
    cases: list[tuple[dict[str, _FakePlugin | None], str, str]] = [
        ({"kohle-deutsche-bank": None}, "Checking", str(garbage)),
        ({"kohle-deutsche-bank": None}, "Checking", str(tmp_path / "missing.csv")),
        ({"fake": _FakePlugin([_cash("C-1")])}, "Nobody", str(present)),
        ({"fake": duplicates}, "Checking", str(present)),
        ({"fake": _FakePlugin(None)}, "Checking", str(present)),
    ]
    app = _app(session_factory)
    before = _state(session_factory)

    async def scenario(pilot) -> None:
        for plugins, cash, path in cases:
            fake = plugins.get("fake")
            if fake is not None:
                _plugins(monkeypatch, {"fake": fake})
            else:
                monkeypatch.undo()
            await _import(pilot, app, cash, path)
            shown = status(app)
            assert shown
            assert not shown.startswith("Import succeeded")
            assert _state(session_factory) == before
            assert app.is_running
            if fake is not None:
                assert shown == _cli_error(copy, monkeypatch, fake, cash, path)
            await pilot.press("escape")

    drive(app, scenario)


def test_a_failure_part_way_writes_nothing(session_factory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _seed(session_factory)
    path = tmp_path / "statement.csv"
    path.write_text("")
    _plugins(monkeypatch, {"fake": _FakePlugin([_cash("C-1"), _cash("C-2"), _cash("C-3")])})
    from kohle.use_cases import journal

    real = journal.post_entry
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("disk on fire")
        return real(*args, **kwargs)

    monkeypatch.setattr(journal, "post_entry", flaky)
    app = _app(session_factory)
    before = _state(session_factory)

    async def scenario(pilot) -> None:
        await _import(pilot, app, "Checking", str(path))
        assert "disk on fire" in status(app)
        assert app.is_running

    drive(app, scenario)

    assert len(calls) == 2
    assert _state(session_factory) == before


def test_import_refused_on_a_reader_device(session_factory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _seed(session_factory)
    plugin = _FakePlugin([_cash("C-1")])
    _plugins(monkeypatch, {"fake": plugin})
    reader = DeviceIsReader(Path("config.toml"))
    app = _app(session_factory, reader)
    before = _state(session_factory)

    async def scenario(pilot) -> None:
        await _import(pilot, app, "Checking", str(tmp_path / "s.csv"))
        assert status(app) == str(reader)

    drive(app, scenario)

    assert plugin.calls == 0
    assert _state(session_factory) == before


def test_no_plugins_disables_the_button(session_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    _plugins(monkeypatch, {})
    app = _app(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("5")
        await pilot.pause()
        assert status(app) == "No plugins found"
        assert app.shell.current_view().query_one("#import-button", Button).disabled

    drive(app, scenario)


def test_an_empty_path_is_refused_before_anything_runs(session_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed(session_factory)
    plugin = _FakePlugin([_cash("C-1")])
    _plugins(monkeypatch, {"fake": plugin})
    app = _app(session_factory)

    async def scenario(pilot) -> None:
        await _import(pilot, app, "Checking", "  ")
        assert status(app) == "file: '  ' is not a file path"

    drive(app, scenario)

    assert plugin.calls == 0
