"""The `?` help popup. Design `dev/design/tui-panes-layout.md` §3, issue 168."""

from datetime import date
from pathlib import Path

import pytest
import time_machine
from textual.widgets import Input

from kohle.app.tui.help import HelpPopup
from kohle.app.tui.tui import KohleApp
from kohle.domain.domain_errors import DeviceIsReader
from kohle.domain.models import AccountType
from kohle.use_cases.accounts import AddAccount
from tests.tui_helpers import cli, drive, help_lines, table

TODAY = date(2026, 6, 30)


def _seed(session_factory, reader: DeviceIsReader | None = None) -> KohleApp:
    for args in (
        ["add-account", "People", "--type", "asset"],
        ["add-account", "Unclassified Expense"],
        ["add-account", "Food"],
        ["add-account", "Groceries", "--parent", "Food"],
        ["add-account", "Rent"],
        ["add-account", "Cash", "--type", "asset"],
    ):
        assert cli(args, session_factory).exit_code == 0
    for day, amount, account in (("2026-06-03", "450", "Groceries"), ("2026-06-01", "600", "Rent")):
        assert cli(["record", day, "x", amount, "--from", "Cash", "--to", account], session_factory).exit_code == 0
    return KohleApp(session_factory, Path("test.db"), reader)


def _open(app: KohleApp) -> HelpPopup:
    assert isinstance(app.screen, HelpPopup)
    return app.screen


def _listed(lines: list[tuple[str, str]]) -> set[str]:
    return {key for keys, _ in lines for key in keys.split(" ")}


def _expected(app: KohleApp) -> set[str]:
    return {
        app.get_key_display(found.binding) for found in app.shell.active_bindings.values() if not found.binding.system
    }


@pytest.mark.parametrize("key", ["1", "2", "3", "4", "5"])
def test_the_help_lists_exactly_the_active_bindings_of_each_view(session_factory, key) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press(key)
        await pilot.pause()
        expected = _expected(app)
        lines = await help_lines(pilot)
        assert _listed(lines) == expected
        assert "?" in expected and "q" in expected

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_help_lists_the_range_field_keys_when_opened_from_the_palette(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("4", "f")
        await pilot.pause()
        assert isinstance(app.focused, Input)
        expected = _expected(app)
        commands = {c.title: c for c in app.get_system_commands(app.shell)}
        commands["Keys"].callback()
        await pilot.pause()
        popup = _open(app)
        own = [line for heading, rows in popup.sections if heading != "Calendar" for line in rows]
        assert _listed(own) == expected
        assert popup.sections[-1][0] == "Calendar"
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is app.shell

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_spendings_escape_reads_up_when_drilled_and_back_at_the_top(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        top = dict(await help_lines(pilot))
        assert top["esc"] == "Back"
        await pilot.press("j", "enter")
        await pilot.pause()
        drilled = dict(await help_lines(pilot))
        assert drilled["esc"] == "Up"

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_escape_and_question_mark_close_it(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        for key in ("escape", "question_mark"):
            await pilot.press("question_mark")
            await pilot.pause()
            _open(app)
            await pilot.press(key)
            await pilot.pause()
            assert app.screen is app.shell

    drive(app, scenario)


def test_a_question_mark_types_into_a_date_field_and_the_filter(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("4", "f")
        await pilot.press("question_mark")
        await pilot.pause()
        assert app.screen is app.shell
        assert isinstance(app.focused, Input)
        assert app.focused.value.endswith("?")
        await pilot.press("escape", "1", "slash", "question_mark")
        await pilot.pause()
        assert app.screen is app.shell
        assert table(app, "accounts").filter_input.value == "?"

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_while_it_is_open_the_shell_keys_and_the_palette_do_nothing(session_factory) -> None:
    app = _seed(session_factory)
    before = cli(["list-operations"], session_factory).output

    async def scenario(pilot) -> None:
        await pilot.press("question_mark")
        await pilot.pause()
        popup = _open(app)
        for key in ("1", "2", "r", "u", "ctrl+r", "ctrl+p", "colon", "i", "q"):
            await pilot.press(key)
            await pilot.pause()
            assert app.screen is popup
            assert app.is_running
        assert app.shell._current == "accounts"

    drive(app, scenario)

    assert cli(["list-operations"], session_factory).output == before


def test_at_80_by_24_it_fits_and_scrolls_with_j(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("question_mark")
        await pilot.pause()
        box = _open(app).query_one("#help")
        assert box.region.height <= 24 and box.region.width <= 80
        assert box.max_scroll_y > 0
        assert box.scroll_y == 0
        await pilot.press("j", "j")
        await pilot.pause()
        assert box.scroll_y > 0
        await pilot.press("k", "k")
        await pilot.pause()
        assert box.scroll_y == 0

    drive(app, scenario, size=(80, 24))


def test_opening_the_help_writes_nothing_on_a_writer_or_a_reader(session_factory) -> None:
    reader = DeviceIsReader(Path("config.toml"))
    for device in (None, reader):
        app = _seed(session_factory, device) if device is None else KohleApp(session_factory, Path("test.db"), device)
        before = cli(["list-operations"], session_factory).output

        async def scenario(pilot) -> None:
            await help_lines(pilot)
            await pilot.press("2", "question_mark", "escape", "escape")

        drive(app, scenario)
        assert cli(["list-operations"], session_factory).output == before


def test_the_tree_keys_are_listed_with_gg(session_factory) -> None:
    app = _seed(session_factory)
    AddAccount(session_factory()).execute("Extra", AccountType.expense).unwrap()

    async def scenario(pilot) -> None:
        lines = dict(await help_lines(pilot))
        assert "gg" in lines
        assert lines["gg"] == "Top"

    drive(app, scenario)


def test_keymap_groups_by_node_and_action_splits_sections_and_drops_system_keys() -> None:
    from textual.binding import ActiveBinding, Binding
    from textual.widget import Widget

    from kohle.app.tui.help import keymap
    from kohle.app.tui.views import View

    view = View(lambda: None)  # type: ignore[arg-type, return-value]
    inner = Widget()
    outer = Widget()
    inner._parent = view
    keys = [
        (view, Binding("f", "edit_range", "Range")),
        (inner, Binding("j", "cursor_down", "Down")),
        (inner, Binding("down", "cursor_down", "Down")),
        (outer, Binding("r", "refresh", "Refresh")),
        (outer, Binding("ctrl+c", "help_quit", "Quit", system=True)),
    ]
    active = {b.key: ActiveBinding(node, b, True) for node, b in keys}

    sections = keymap(active, view, "Budget", lambda b: b.key)

    assert sections == [
        ("Everywhere", [("r", "Refresh")]),
        ("Budget", [("f", "Range"), ("j down", "Down")]),
    ]
