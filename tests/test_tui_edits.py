"""Cell edits.

Issues 159 and 160."""

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest
import time_machine
from sqlalchemy import select
from textual.app import App, ComposeResult
from textual.pilot import Pilot

from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views.accounts import AccountsView
from kohle.app.tui.widgets.table_editor.column_editor import ColumnEditorBuilder
from kohle.app.tui.widgets.table_editor.fuzzy_picker import FuzzyPicker
from kohle.app.tui.widgets.table_editor.table_controller import TableControllerBuilder
from kohle.app.tui.widgets.table_editor.table_edit_policy import EditPolicyBuilder
from kohle.app.tui.widgets.table_editor.table_editor import TableEditor
from kohle.core.result import Result
from kohle.domain.domain_errors import (
    DeviceIsReader,
    DuplicateAccountName,
    EmptyIBAN,
    ParentHasPostings,
)
from kohle.domain.models import Account, AccountType, JournalEntry
from kohle.use_cases.accounts import (
    PEOPLE_ROOT,
    FindAccountId,
    ListAccount,
    MoveAccount,
)
from kohle.use_cases.edits import Edited
from kohle.use_cases.operations import ListOperations
from tests.tui_helpers import cli, drive, status, table, table_rows, until

IBAN = "DE89370400440532013000"


@pytest.fixture
def ledger(session_factory):
    with session_factory() as session:
        session.add(Account(name=PEOPLE_ROOT, type=AccountType.asset))
        session.commit()
    assert cli(["account", "add", "Checking", "--type", "asset"], session_factory).exit_code == 0
    for name in ("Food", "Groceris", "Home"):
        assert cli(["account", "add", name], session_factory).exit_code == 0
    return session_factory


def _app(factory, reader: DeviceIsReader | None = None) -> KohleApp:
    return KohleApp(factory, Path("test.db"), reader)


def _groups(factory) -> int:
    return len(ListOperations(factory()).execute().unwrap())


def _account(factory, name: str):
    return next(a for a in ListAccount(factory()).execute().unwrap() if a.name == name)


def _names(app: KohleApp) -> list[str]:
    return [row[0].strip(" ▾▸") for row in table_rows(app, "accounts")]


async def _goto(pilot: Pilot, app: KohleApp, name: str, column: int = 0) -> None:
    grid = table(app, "accounts").grid
    for _ in range(grid.row_count):
        if _names(app)[grid.cursor_row] == name:
            break
        await pilot.press("j")
    assert _names(app)[grid.cursor_row] == name
    while grid.cursor_column != column:
        await pilot.press("w" if grid.cursor_column < column else "b")
    # Load the right pane now, so no follow timer fires a read later in the test.
    view = app.shell.query_one(AccountsView)
    view._stop_follow()
    view.follow_cursor()


async def _edit(pilot: Pilot, app: KohleApp, name: str, column: int, text: str | None = None) -> None:
    """Open the editor on a cell and replace what it holds with `text`."""
    await _goto(pilot, app, name, column)
    await pilot.press("e")
    await pilot.pause()
    if text is not None:
        await pilot.press("ctrl+u", *text)


async def _move(pilot: Pilot, app: KohleApp, name: str) -> None:
    await _goto(pilot, app, name)
    await pilot.press("m")
    await pilot.pause()


def _editor(app: KohleApp):
    return table(app, "accounts").cell_editor


def _is_open(app: KohleApp) -> bool:
    return _editor(app).display and table(app, "accounts").busy


def test_rename_then_undo_and_redo(ledger) -> None:
    app = _app(ledger)
    before = _groups(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 0, "Groceries")
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "Renamed account Groceris to Groceries"
        assert "Groceries" in _names(app) and "Groceris" not in _names(app)
        assert not table(app, "accounts").busy
        assert _groups(ledger) == before + 1
        await pilot.press("u")
        await pilot.pause()
        assert "Groceris" in _names(app) and "Groceries" not in _names(app)
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert "Groceries" in _names(app) and "Groceris" not in _names(app)

    drive(app, scenario)


def test_the_cursor_stays_on_the_renamed_account(ledger) -> None:
    app = _app(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 0, "Zebra")
        await pilot.press("enter")
        await pilot.pause()
        grid = table(app, "accounts").grid
        assert _names(app)[grid.cursor_row] == "Zebra"
        assert grid.cursor_column == 0

    drive(app, scenario)


def test_refused_edit_keeps_the_editor_open_with_the_typed_text(ledger) -> None:
    app = _app(ledger)
    before = _groups(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 0, "Food")
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == str(DuplicateAccountName("Food"))
        assert _is_open(app)
        assert _editor(app).value == "Food"
        assert _editor(app).has_focus
        assert _groups(ledger) == before
        # The TUI runs on: the typed text can be corrected and saved.
        await pilot.press("ctrl+u", *"Groceries")
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "Renamed account Groceris to Groceries"
        assert not _is_open(app)

    drive(app, scenario)
    assert _groups(ledger) == before + 1


def test_a_refused_edit_can_be_cancelled(ledger) -> None:
    app = _app(ledger)
    before = _groups(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 0, "Food")
        await pilot.press("enter")
        await pilot.press("escape")
        await pilot.pause()
        assert not _is_open(app)
        assert "Groceris" in _names(app)

    drive(app, scenario)
    assert _groups(ledger) == before


def test_move_under_a_parent_with_postings_is_refused(ledger) -> None:
    assert (
        cli(["record", "2026-03-05", "Corner shop", "80", "--from", "Checking", "--to", "Food"], ledger).exit_code == 0
    )
    app = _app(ledger)
    before = _groups(ledger)
    groceris = _account(ledger, "Groceris").id
    expected = str(MoveAccount(ledger()).execute(groceris, _account(ledger, "Food").id).unwrap_err())
    assert isinstance(MoveAccount(ledger()).execute(groceris, _account(ledger, "Food").id).unwrap_err(), ParentHasPostings)

    async def scenario(pilot: Pilot) -> None:
        await _move(pilot, app, "Groceris")
        assert isinstance(app.screen, FuzzyPicker)
        await pilot.press(*"food", "enter")
        await pilot.pause()
        assert status(app) == expected
        assert isinstance(app.screen, FuzzyPicker)
        assert app.screen.filter.value == "food"
        assert _groups(ledger) == before
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, FuzzyPicker)
        assert not table(app, "accounts").busy

    drive(app, scenario)
    assert _groups(ledger) == before
    assert _account(ledger, "Groceris").parent_id is None


def test_noop_edit_says_nothing_changed(ledger) -> None:
    app = _app(ledger)
    before = _groups(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 0)
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "Account Groceris already has that name; nothing changed"
        assert not table(app, "accounts").busy
        await _edit(pilot, app, "Groceris", 2)
        await pilot.press("ctrl+x")
        await pilot.pause()
        assert status(app) == "Groceris has no IBAN; nothing changed"
        await _move(pilot, app, "Groceris")
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "Groceris is already at the top level; nothing changed"

    drive(app, scenario)
    assert _groups(ledger) == before


def test_iban_clear_and_parent_top_level_choice(ledger) -> None:
    app = _app(ledger)
    before = _groups(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 2, "")
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == str(EmptyIBAN())
        assert _is_open(app)
        await pilot.press(*IBAN, "enter")
        await pilot.pause()
        assert status(app) == f"Set the IBAN of Groceris to {IBAN}"
        assert _account(ledger, "Groceris").iban == IBAN
        assert _groups(ledger) == before + 1

        await _edit(pilot, app, "Groceris", 2)
        assert _editor(app).value == IBAN
        await pilot.press("ctrl+x")
        await pilot.pause()
        assert status(app) == "Cleared the IBAN of Groceris"
        assert _account(ledger, "Groceris").iban is None
        assert _groups(ledger) == before + 2

        await _move(pilot, app, "Groceris")
        await pilot.press(*"home", "enter")
        await pilot.pause()
        assert status(app) == "Moved Groceris under Home"
        assert _account(ledger, "Groceris").parent_name == "Home"
        assert _groups(ledger) == before + 3
        assert table_rows(app, "accounts")[_names(app).index("Groceris")][0] == "      Groceris"

        await _move(pilot, app, "Groceris")
        picker = app.screen
        assert isinstance(picker, FuzzyPicker)
        home = next(i for i, (_, v) in enumerate(picker.choices) if v == _account(ledger, "Home").id)
        assert picker.options.highlighted == picker.shown.index(home)
        await pilot.press(*"top", "enter")
        await pilot.pause()
        assert status(app) == "Moved Groceris to the top level"
        assert _account(ledger, "Groceris").parent_id is None
        assert _groups(ledger) == before + 4

    drive(app, scenario)


def test_ctrl_x_cuts_in_the_name_editor_and_clears_only_the_iban(ledger) -> None:
    app = _app(ledger)
    before = _groups(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 0)
        await pilot.press("home", "shift+end", "ctrl+x")
        await pilot.pause()
        assert _editor(app).value == ""
        assert _is_open(app)
        assert _groups(ledger) == before

    drive(app, scenario)


def test_a_clearable_editor_is_the_only_one_that_binds_ctrl_x(ledger) -> None:
    app = _app(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 0)
        assert table(app, "accounts").check_action("clear_cell", ()) is False
        await pilot.press("escape")
        await _edit(pilot, app, "Groceris", 2)
        assert table(app, "accounts").check_action("clear_cell", ()) is True

    drive(app, scenario)


def test_the_global_keys_are_off_while_an_editor_is_open(ledger) -> None:
    app = _app(ledger)
    before = _groups(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 0, "")
        await pilot.press("1", "r", "u")
        assert _editor(app).value == "1ru"
        await pilot.press("ctrl+r", "ctrl+p")
        await pilot.pause()
        assert app.screen is app.shell
        assert _is_open(app)
        assert status(app) == ""
        assert _groups(ledger) == before

    drive(app, scenario)


def test_escape_closes_the_editor_and_writes_nothing(ledger) -> None:
    app = _app(ledger)
    before = _groups(ledger)

    async def scenario(pilot: Pilot) -> None:
        await _edit(pilot, app, "Groceris", 0, "Other")
        await pilot.press("escape")
        await pilot.pause()
        assert not _is_open(app)
        assert "Groceris" in _names(app)
        assert table(app, "accounts").grid.has_focus

    drive(app, scenario)
    assert _groups(ledger) == before


@dataclass(frozen=True, slots=True)
class _Pair:
    id: int
    first: str
    second: str
    fixed: str


class _Set:
    def __init__(self, session: object) -> None: ...

    def execute(self, entity_id: int, value: str | None) -> Result[Edited[str | None], Exception]:
        return Result.ok(Edited("a", value))


def _said(row: _Pair, edited: Edited[str | None], shown: str) -> str:
    return shown


class _PairApp(App[None]):
    reader = None

    def __init__(self) -> None:
        super().__init__()
        self.said: list[str] = []
        editor = ColumnEditorBuilder.for_use_case(_Set, _Pair, key="id", said=_said)
        self.editor = TableEditor(
            TableControllerBuilder.for_model(_Pair, key="id")
            .edit_policy(EditPolicyBuilder.for_model(_Pair).visible(["first", "second", "fixed"]).readonly(["fixed"]).build())
            .editor("first", editor.build())
            .editor("second", editor.build())
            .build(lambda: None)
        )

    def say(self, text: str, error: bool = False) -> None:
        self.said.append(text)

    def compose(self) -> ComposeResult:
        yield self.editor

    def on_mount(self) -> None:
        self.editor.show([_Pair(1, "a", "b", "c")])
        self.editor.focus_table()


def test_a_read_only_column_cannot_be_edited() -> None:
    app = _PairApp()

    async def scenario(pilot: Pilot) -> None:
        await pilot.press("w", "w", "e")
        await pilot.pause()
        assert app.said == ["fixed cannot be edited"]
        assert not app.editor.busy

    drive(app, scenario)  # type: ignore[arg-type]


def test_the_cell_editor_sits_over_the_cursor_cell_after_scrolling(session_factory) -> None:
    for i in range(30):
        assert cli(["account", "add", f"Account number {i:02d}", "--type", "asset"], session_factory).exit_code == 0
    app = _app(session_factory)

    async def scenario(pilot: Pilot) -> None:
        await pilot.press("G")
        await pilot.press("w", "w")
        await pilot.pause()
        grid = table(app, "accounts").grid
        assert grid.scroll_y > 0 and grid.scroll_x > 0
        await pilot.press("e")
        await pilot.pause()
        cell = grid._get_cell_region(grid.cursor_coordinate)
        expected = grid.region.offset + cell.offset - grid.scroll_offset
        assert (_editor(app).region.x, _editor(app).region.y) == (expected.x, expected.y)
        assert _editor(app).region.width >= 24

    drive(app, scenario, size=(60, 12))


TODAY = date(2026, 3, 30)


@pytest.fixture
def statement(ledger):
    assert cli(["account", "add", "Groceries", "--type", "expense"], ledger).exit_code == 0
    for day, description in (("2026-03-05", "market"), ("2026-03-10", "bakery")):
        result = cli(["record", day, description, "12.50", "--from", "Checking", "--to", "Groceries"], ledger)
        assert result.exit_code == 0, result.output
    with ledger() as session:
        bakery = session.scalars(select(JournalEntry).where(JournalEntry.description == "bakery")).one()
        bakery.reference = "1:abc"
        session.commit()
    return ledger


def _descriptions(app: KohleApp) -> list[str]:
    return [row[1] for row in table_rows(app, "accounts", 1)]


async def _show_lines(pilot: Pilot, app: KohleApp) -> None:
    await _goto(pilot, app, "Checking")
    await until(pilot, lambda: _descriptions(app) == ["market", "bakery"])
    await pilot.press("l")


async def _edit_description(pilot: Pilot, app: KohleApp, row: int, text: str) -> None:
    await pilot.press(*["j"] * row)
    await pilot.press("e")
    await pilot.pause()
    await pilot.press("ctrl+u", *text, "enter")
    await pilot.pause()


def test_description_edit_is_one_undoable_group(statement) -> None:
    app = _app(statement)
    before = _groups(statement)

    async def scenario(pilot: Pilot) -> None:
        await _show_lines(pilot, app)
        await _edit_description(pilot, app, 0, "supermarket")
        assert _descriptions(app) == ["supermarket", "bakery"]
        assert re.fullmatch(r"Set the description of entry \d+", status(app))
        assert not table(app, "accounts", 1).busy
        assert _groups(statement) == before + 1
        await pilot.press("u")
        await pilot.pause()
        assert _descriptions(app) == ["market", "bakery"]

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)
    assert _groups(statement) == before + 2


def test_description_edit_of_an_imported_entry_is_refused(statement) -> None:
    app = _app(statement)
    before = _groups(statement)

    async def scenario(pilot: Pilot) -> None:
        await _show_lines(pilot, app)
        await _edit_description(pilot, app, 1, "bread")
        assert status(app).endswith("was imported: its description is the bank's and cannot be changed")
        assert table(app, "accounts", 1).busy
        assert _descriptions(app) == ["market", "bakery"]
        await pilot.press("escape")
        await pilot.pause()
        assert not table(app, "accounts", 1).busy

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)
    assert _groups(statement) == before


def test_description_noop_says_nothing_changed(statement) -> None:
    app = _app(statement)
    before = _groups(statement)

    async def scenario(pilot: Pilot) -> None:
        await _show_lines(pilot, app)
        await _edit_description(pilot, app, 0, "market")
        assert re.fullmatch(r"Entry \d+ already has that description; nothing changed", status(app))
        assert not table(app, "accounts", 1).busy
        await _edit_description(pilot, app, 1, "bakery")
        assert re.fullmatch(r"Entry \d+ already has that description; nothing changed", status(app))
        assert not table(app, "accounts", 1).busy

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)
    assert _groups(statement) == before


def test_description_edit_refused_on_a_reader_device(statement) -> None:
    reader = DeviceIsReader(Path("config.toml"))
    app = _app(statement, reader)
    before = _groups(statement)

    async def scenario(pilot: Pilot) -> None:
        await _show_lines(pilot, app)
        await pilot.press("e")
        await pilot.pause()
        assert status(app) == str(reader)
        assert not table(app, "accounts", 1).busy

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)
    assert _groups(statement) == before


def test_edits_refused_on_a_reader_device(ledger) -> None:
    reader = DeviceIsReader(Path("config.toml"))
    app = _app(ledger, reader)
    before = _groups(ledger)

    async def scenario(pilot: Pilot) -> None:
        for key, column in ("e", 0), ("e", 1), ("m", 0):
            await _goto(pilot, app, "Groceris", column)
            await pilot.press(key)
            await pilot.pause()
            assert status(app) == str(reader)
            assert not table(app, "accounts").busy
            assert not isinstance(app.screen, FuzzyPicker)
            assert not _editor(app).display
            app.shell.status_bar.show("")

    drive(app, scenario)
    assert _groups(ledger) == before
    assert FindAccountId(ledger()).execute("Groceris").is_ok
