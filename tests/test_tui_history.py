"""Undo, redo and the history screen.

Issue 158."""

from pathlib import Path

import pytest
from textual.widgets import Input

from kohle.app.texts import group_time, undo_status
from kohle.app.tui.tui import KohleApp
from kohle.domain.domain_errors import DeviceIsReader
from kohle.use_cases.accounts import ListAccount
from kohle.use_cases.operations import ListOperations, Redo, Undo
from tests.tui_helpers import cli, drive, status, table, table_rows


def _app(factory, reader: DeviceIsReader | None = None) -> KohleApp:
    return KohleApp(factory, Path("test.db"), reader)


def _names(factory) -> list[str]:
    return [row.name for row in ListAccount(factory()).execute().unwrap()]


def _groups(factory) -> list:
    return ListOperations(factory()).execute().unwrap()


def _add(factory, name: str) -> None:
    assert cli(["account", "add", name, "--type", "asset"], factory).exit_code == 0


def test_undo_and_redo_act_on_the_newest_group(session_factory) -> None:
    _add(session_factory, "Checking")
    _add(session_factory, "Savings")
    app = _app(session_factory)
    label = _groups(session_factory)[0].label

    async def scenario(pilot) -> None:
        assert [r[0].strip(" ▾") for r in table_rows(app, "accounts")] == ["Assets", "Checking", "Savings"]
        await pilot.press("u")
        await pilot.pause()
        assert status(app) == f"Undid group 2: {label}"
        assert [r[0].strip(" ▾") for r in table_rows(app, "accounts")] == ["Assets", "Checking"]
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert status(app) == f"Redid group 2: {label}"
        assert [r[0].strip(" ▾") for r in table_rows(app, "accounts")] == ["Assets", "Checking", "Savings"]

    drive(app, scenario)

    assert _names(session_factory) == ["Checking", "Savings"]


def test_messages_are_the_clis(session_factory) -> None:
    _add(session_factory, "Checking")
    app = _app(session_factory)
    seen: list[str] = []

    async def scenario(pilot) -> None:
        await pilot.press("u")
        await pilot.pause()
        seen.append(status(app))
        await pilot.press("ctrl+r")
        await pilot.pause()
        seen.append(status(app))

    drive(app, scenario)

    assert seen[0] == cli(["undo"], session_factory).output.strip()
    assert seen[1] == cli(["redo"], session_factory).output.strip()


def test_refused_undo_names_the_blocking_groups(session_factory) -> None:
    _add(session_factory, "Checking")
    assert cli(["account", "rename", "Checking", "Current"], session_factory).exit_code == 0
    expected = Undo(session_factory()).execute(1).unwrap_err()
    app = _app(session_factory)
    before = _groups(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("5")
        await pilot.pause()
        await pilot.press("G")
        await pilot.press("u")
        await pilot.pause()
        assert status(app) == str(expected)
        assert "2" in status(app)

    drive(app, scenario)

    assert _groups(session_factory) == before
    assert _names(session_factory) == ["Current"]


def test_nothing_to_redo_writes_nothing(session_factory) -> None:
    _add(session_factory, "Checking")
    app = _app(session_factory)
    expected = Redo(session_factory()).execute().unwrap_err()
    before = _groups(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert status(app) == str(expected)

    drive(app, scenario)

    assert _groups(session_factory) == before


def test_history_lists_groups_and_undoes_the_selected_one(session_factory) -> None:
    _add(session_factory, "Checking")
    _add(session_factory, "Savings")
    cli(["undo", "1"], session_factory)
    groups = _groups(session_factory)
    app = _app(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("5")
        await pilot.pause()
        rows = table_rows(app, "history")
        assert rows == [
            [str(g.group_id), group_time(g), g.label or "-", undo_status(g) or "-"] for g in groups
        ]
        assert any(row[3].startswith("undone by") for row in rows)
        # The cursor starts on the newest group, group 3, the CLI's undo; group 2 is next.
        await pilot.press("j")
        await pilot.pause()
        await pilot.press("u")
        await pilot.pause()
        assert status(app).startswith("Undid group 2: ")
        assert _names(session_factory) == []
        assert any(row[3] == "undone by 4" for row in table_rows(app, "history"))
        grid = table(app, "history").grid
        assert [("dim" in str(grid.get_row_at(i)[0].style)) for i in range(4)] == [False, False, True, True]

    drive(app, scenario)


def test_history_u_ignores_the_filter_input(session_factory) -> None:
    _add(session_factory, "Checking")
    app = _app(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("5", "slash", "u")
        await pilot.pause()
        assert table(app, "history").filter_input.value == "u"
        assert isinstance(app.focused, Input)

    drive(app, scenario)

    assert _names(session_factory) == ["Checking"]


@pytest.mark.parametrize("keys", [("u",), ("ctrl+r",), ("6", "u")])
def test_undo_and_redo_refused_on_a_reader_device(session_factory, monkeypatch, keys) -> None:
    _add(session_factory, "Checking")
    reader = DeviceIsReader(Path("config.toml"))
    app = _app(session_factory, reader)
    built: list[str] = []
    for module, name in (("tui", "Undo"), ("tui", "Redo"), ("views.history", "Undo")):
        monkeypatch.setattr(f"kohle.app.tui.{module}.{name}", lambda *_, _n=name: built.append(_n))
    before = _groups(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press(*keys)
        await pilot.pause()
        assert status(app) == str(reader)

    drive(app, scenario)

    assert built == []
    assert _groups(session_factory) == before
