"""Guarantees of the panes layout: browsing writes nothing, and 80 by 24 works.

Issue 174, design `dev/design/tui-panes-layout.md` §11."""

from pathlib import Path

import pytest
import time_machine
from textual.pilot import Pilot

from kohle.app.tui.help import HelpPopup
from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views.statement import StatementPane
from kohle.app.tui.widgets.date_picker import CalendarPopup
from kohle.domain.domain_errors import DeviceIsReader
from tests.test_tui_edits import _goto
from tests.test_tui_guarantees import (
    TODAY,
    _app,
    _group_count,
    _list_operations,
    _snapshot,
)
from tests.test_tui_guarantees import ledger as _ledger
from tests.tui_helpers import drive, status, table

ledger = _ledger
DEVICES = ["writer", "reader"]
SIZES = [(140, 40), (80, 24), (60, 20), (40, 12), (80, 24), (140, 40)]


def _device(factory, name: str) -> KohleApp:
    return _app(factory, DeviceIsReader(Path("config.toml")) if name == "reader" else None)


async def _calendar(pilot: Pilot, app: KohleApp, *open_keys: str) -> None:
    """Open the from calendar, move, choose, then try a refused day and close."""
    await pilot.press(*open_keys)
    await pilot.pause()
    await pilot.press("down")
    await pilot.pause()
    assert isinstance(app.screen, CalendarPopup)
    await pilot.press("h", "k", "enter")
    await pilot.pause()
    assert not isinstance(app.screen, CalendarPopup)
    await pilot.press(*open_keys, "down")
    await pilot.pause()
    await pilot.press("right_curly_bracket", "enter")
    await pilot.pause()
    assert isinstance(app.screen, CalendarPopup)
    await pilot.press("escape")
    await pilot.pause()
    assert not isinstance(app.screen, CalendarPopup)


@pytest.mark.parametrize("device", DEVICES)
def test_browsing_the_panes_and_the_calendar_writes_nothing(ledger, monkeypatch, device: str) -> None:
    app = _device(ledger, device)
    operations = _list_operations(ledger)
    snapshot = _snapshot(ledger)
    groups = _group_count(ledger)

    async def scenario(pilot: Pilot) -> None:
        for key in "12345":
            await pilot.press(key)
            await pilot.pause()
            await pilot.press("question_mark")
            await pilot.pause()
            assert isinstance(app.screen, HelpPopup)
            await pilot.press("escape")
            await pilot.pause()
        for name in ("Accounts", "Net worth", "Spending", "Budget", "History"):
            await pilot.press("colon", *name.lower().replace(" ", ""), "enter")
            await pilot.pause()
            await pilot.press("question_mark", "escape")
            await pilot.pause()
        await pilot.press("1")
        await _goto(pilot, app, "Checking")
        await pilot.press("j", "k", "j", "j", "k", "k", "j")
        await pilot.pause(0.5)
        await pilot.press("l", "h", "enter", "enter", "slash", *"che", "escape")
        await pilot.pause()
        await _calendar(pilot, app, "f")
        await pilot.press("right_square_bracket", "left_square_bracket")
        await pilot.press("3")
        await _calendar(pilot, app, "f")
        await pilot.press("4")
        await _calendar(pilot, app, "f")
        await pilot.press("2", "v")
        await pilot.pause()
        await _calendar(pilot, app, "f")
        await pilot.press("1")
        await pilot.pause()
        assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)

    assert _list_operations(ledger) == operations
    assert _snapshot(ledger) == snapshot
    assert _group_count(ledger) == groups


def test_80_by_24_shows_both_panes_the_status_bar_and_survives_an_undo(ledger) -> None:
    app = _app(ledger)

    async def scenario(pilot: Pilot) -> None:
        await pilot.pause()
        screen = app.screen.region
        for widget in (table(app, "accounts", 0), app.shell.query_one(StatementPane), app.shell.status_bar):
            assert widget.region.width > 0 and widget.region.height > 0
            assert screen.contains_region(widget.region)
        await pilot.press("u")
        await pilot.pause()
        assert status(app)
        bar = app.shell.status_bar
        assert bar.region.height > 0 and screen.contains_region(bar.region)
        assert bar.display

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario, size=(80, 24))


def test_80_by_24_opens_the_calendar_inside_the_screen(ledger) -> None:
    app = _app(ledger)

    async def scenario(pilot: Pilot) -> None:
        await pilot.press("f", "down")
        await pilot.pause()
        assert isinstance(app.screen, CalendarPopup)
        box = app.screen.query_one("#calendar")
        assert app.screen.region.contains_region(box.region)
        await pilot.press("escape")
        await pilot.pause()
        assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario, size=(80, 24))


def test_80_by_24_shows_each_view(ledger) -> None:
    app = _app(ledger)

    async def scenario(pilot: Pilot) -> None:
        for key in "12345":
            await pilot.press(key)
            await pilot.pause()
            view = app.shell.query_one(f"#{app.shell._current}")
            assert view.display and app.screen.region.contains_region(view.region)
        assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario, size=(80, 24))


def test_resizing_through_small_sizes_never_crashes(ledger) -> None:
    app = _app(ledger)

    async def scenario(pilot: Pilot) -> None:
        for key in ("1", "2", "3", "4", "5", "1"):
            await pilot.press(key)
            for size in SIZES:
                await pilot.resize_terminal(*size)
                await pilot.pause()
                assert app.is_running
        await pilot.press("f", "down")
        await pilot.pause()
        for size in SIZES:
            await pilot.resize_terminal(*size)
            await pilot.pause()
            assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)
