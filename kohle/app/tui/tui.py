import sys
from collections.abc import Callable, Iterable
from functools import partial
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from sqlalchemy.orm import Session, sessionmaker
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding, BindingType
from textual.screen import Screen
from textual.widgets import ContentSwitcher, Static

from kohle.app.texts import reverted_text
from kohle.app.tui.colours import ERROR
from kohle.app.tui.help import HelpPopup, calendar_keys, keymap
from kohle.app.tui.views import View
from kohle.app.tui.views.about import AboutView
from kohle.app.tui.views.accounts import AccountsView
from kohle.app.tui.views.budget import BudgetView
from kohle.app.tui.views.history import HistoryView
from kohle.app.tui.views.import_statement import ImportDialog
from kohle.app.tui.views.net_worth import NetWorthView
from kohle.app.tui.views.spending import SpendingView
from kohle.app.tui.widgets.table_editor.table_editor import TableEditor
from kohle.core.result import Result
from kohle.db.connection import ledger_mode, ledger_path
from kohle.db.schema import open_ledger
from kohle.domain.domain_errors import DeviceIsReader
from kohle.infrastructure.device_config import load_device_config
from kohle.plugin.plugin_manager import load_calendar_plugins
from kohle.use_cases.operations import Redo, Undo

VIEWS: tuple[tuple[str, str, str, type[View]], ...] = (
    ("accounts", "Accounts", "1", AccountsView),
    ("net-worth", "Net worth", "2", NetWorthView),
    ("spending", "Spending", "3", SpendingView),
    ("budget", "Budget", "4", BudgetView),
    ("history", "History", "5", HistoryView),
    ("about", "About", "6", AboutView),
)

_GLOBAL_ACTIONS = frozenset({"view", "refresh", "back", "undo", "redo", "import", "import_trades", "help"})


class StatusBar(Static):
    DEFAULT_CSS = "StatusBar { height: auto; max-height: 3; }"

    def __init__(self) -> None:
        super().__init__("")
        self.text = ""

    def show(self, text: str, error: bool = False) -> None:
        self.text = text
        self.update(Text(text, style=ERROR if error else ""))


class Shell(Screen):
    BINDINGS: ClassVar[list[BindingType]] = [
        *(Binding(key, f"view('{view_id}')", title) for view_id, title, key, _ in VIEWS),
        Binding("i", "import", "Import"),
        Binding("t", "import_trades", "Import trades"),
        Binding("r", "refresh", "Refresh"),
        Binding("escape", "back", "Back", show=False),
        Binding("u", "undo", "Undo"),
        Binding("ctrl+r", "redo", "Redo"),
        Binding("colon", "app.command_palette", "Palette"),
        Binding("question_mark", "help", "Keys"),
        Binding("q", "app.quit", "Quit"),
    ]

    DEFAULT_CSS = """
    Shell #header { height: 1; dock: top; background: $boost; }
    Shell #views { height: 1fr; }
    Shell #hint { height: 1; color: $text-muted; }
    """

    def __init__(self) -> None:
        super().__init__()
        self.status_bar = StatusBar()
        self._current = VIEWS[0][0]
        self._back: list[str] = []

    @property
    def kohle(self) -> "KohleApp":
        assert isinstance(self.app, KohleApp)
        return self.app

    def _title(self) -> str:
        return next(title for view_id, title, _, _ in VIEWS if view_id == self._current)

    def _header(self) -> Text:
        header = Text.assemble("kohle  ", (self._title(), "bold"))
        if self.kohle.reader is not None:
            header.append("  READER", style="bold reverse")
        return header

    def compose(self) -> ComposeResult:
        yield Static(self._header(), id="header")
        with ContentSwitcher(initial=self._current, id="views"):
            for view_id, _, _, view in VIEWS:
                widget = view(self.kohle.make_session)
                widget.id = view_id
                yield widget
        yield self.status_bar
        yield Static(": palette  ? keys", id="hint")

    def current_view(self) -> View:
        return self.query_one(f"#{self._current}", View)

    @property
    def busy(self) -> bool:
        return any(table.busy for table in self.current_view().query(TableEditor))

    def reload_current(self) -> None:
        self.current_view().reload()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "back" and not self._back:
            return False
        return not (action in _GLOBAL_ACTIONS and self.busy)

    def show_view(self, view_id: str) -> None:
        if view_id == self._current:
            return
        self._back.append(self._current)
        self._show(view_id)

    def _show(self, view_id: str) -> None:
        self._current = view_id
        self.query_one("#views", ContentSwitcher).current = view_id
        self.query_one("#header", Static).update(self._header())
        self.reload_current()
        self.current_view().focus_table()

    def run_view_command(self, view_id: str, action: str) -> None:
        self.show_view(view_id)
        getattr(self.current_view(), f"action_{action}")()

    def on_mount(self) -> None:
        self._show(self._current)

    def open_import(self, trades: bool = False) -> None:
        self.app.push_screen(ImportDialog(trades))

    def action_import(self) -> None:
        self.open_import()

    def action_import_trades(self) -> None:
        self.open_import(trades=True)

    def action_view(self, view_id: str) -> None:
        self.show_view(view_id)

    def action_refresh(self) -> None:
        self.reload_current()

    def action_undo(self) -> None:
        self.kohle.write(lambda: Undo(self.kohle.make_session()).execute(), reverted_text)

    def action_redo(self) -> None:
        self.kohle.write(lambda: Redo(self.kohle.make_session()).execute(), reverted_text)

    def action_back(self) -> None:
        self._show(self._back.pop())

    def action_help(self) -> None:
        display = self.kohle.get_key_display
        sections = keymap(self.active_bindings, self.current_view(), self._title(), display)
        self.app.push_screen(HelpPopup([*sections, calendar_keys(display)]))


class KohleApp(App):
    def __init__(self, make_session: sessionmaker[Session], ledger: Path, reader: DeviceIsReader | None) -> None:
        super().__init__()
        self.make_session = make_session
        self.ledger = ledger
        self.reader = reader
        self.calendars = load_calendar_plugins()
        self.shell = Shell()
        self._read_error: Exception | None = None

    def get_default_screen(self) -> Screen:
        return self.shell

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return not (action == "command_palette" and (self.shell.busy or self.screen is not self.shell))

    def get_system_commands(self, screen: Screen) -> Iterable[SystemCommand]:
        for view_id, title, _, _ in VIEWS:
            yield SystemCommand(title, f"Show {title}", partial(self.shell.show_view, view_id))
        yield SystemCommand("Import statement", "Import a statement file through an importer plugin", self.shell.open_import)
        yield SystemCommand("Import trades", "Import a broker file; trades also need an instrument account", self.shell.action_import_trades)
        for view_id, _, _, view in VIEWS:
            for title, helptext, action in view.COMMANDS:
                yield SystemCommand(title, helptext, partial(self.shell.run_view_command, view_id, action))
        yield SystemCommand("Undo", "Undo the newest change still in effect", self.shell.action_undo)
        yield SystemCommand("Redo", "Revert the newest undo", self.shell.action_redo)
        yield SystemCommand("Refresh", "Reload the current screen", self.shell.reload_current)
        yield SystemCommand("Keys", "Show the keys this screen answers to", self.shell.action_help)
        # Theming waits for a later release, and screenshots are not a ledger action.
        yield from (c for c in super().get_system_commands(screen) if c.title == "Quit")

    def say(self, text: str, error: bool = False) -> None:
        self.shell.status_bar.show(text, error)

    def read[T, E: Exception](self, call: Callable[[], Result[T, E]]) -> T | None:
        """Run one read use case. An error is shown in the status bar and
        returned as None, so the caller clears what it showed."""
        result = call()
        if result.is_err:
            self._read_error = result.unwrap_err()
            self.say(str(self._read_error), error=True)
            return None
        return result.unwrap()

    def write[T, E: Exception](self, call: Callable[[], Result[T, E]], said: Callable[[T], str]) -> Exception | None:
        """Refuse on a reader before `call` runs. Otherwise run it, show
        `said(value)` or the error, and on success reload the current view.
        Returns the error, which an editor shows beside its input."""
        if self.reader is not None:
            self.say(str(self.reader), error=True)
            return self.reader
        result = call()
        if result.is_err:
            error = result.unwrap_err()
            self.say(str(error), error=True)
            return error
        message = said(result.unwrap())
        self.say(message)
        self._read_error = None
        self.shell.reload_current()
        if self._read_error is not None:
            self.say(f"{message} — refresh failed: {self._read_error}", error=True)
        return None


def startup() -> Result[KohleApp, Exception]:
    loaded = load_device_config()
    if loaded.is_err:
        return Result.err(loaded.unwrap_err())
    config = loaded.unwrap()
    path, mode = ledger_path(config), ledger_mode(config)
    opened = open_ledger(path, mode)
    if opened.is_err:
        return Result.err(opened.unwrap_err())
    reader = DeviceIsReader(config.path) if mode == "reader" else None
    return Result.ok(KohleApp(opened.unwrap(), path, reader))


def main() -> None:
    started = startup()
    if started.is_err:
        sys.exit(f"Error: {started.unwrap_err()}")
    started.unwrap().run()


if __name__ == "__main__":
    main()
