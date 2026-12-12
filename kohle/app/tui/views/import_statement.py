from typing import TYPE_CHECKING, ClassVar, cast

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.suggester import SuggestFromList
from textual.widgets import Button, Input, Label, Select, Static

from kohle.app.importing import import_statement_file
from kohle.app.parsing import parse_path
from kohle.app.texts import NO_PLUGINS, import_done_text
from kohle.app.tui.widgets.path_suggester import PathSuggester
from kohle.plugin.importer_plugin import StatementImporterPlugin
from kohle.plugin.plugin_manager import load_plugins
from kohle.use_cases.accounts import ListAccount

if TYPE_CHECKING:
    from kohle.app.tui.tui import KohleApp


class ImportDialog(ModalScreen[None]):
    """`trades=True` adds the instrument account that a broker file's
    securities post to."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "dismiss", "Close")]

    DEFAULT_CSS = """
    ImportDialog { align: center middle; }
    ImportDialog #import-form { width: 70; height: auto; border: round $primary; background: $surface; padding: 0 2 1 2; }
    ImportDialog Label { padding: 1 0 0 0; }
    ImportDialog #import-title { width: 100%; text-align: center; }
    ImportDialog #import-hint { color: $text-muted; padding-top: 1; }
    ImportDialog #import-actions { height: auto; align-horizontal: center; }
    ImportDialog Button { margin-top: 1; }
    ImportDialog #import-error { color: red; height: auto; }
    """

    def __init__(self, trades: bool = False) -> None:
        super().__init__()
        self.trades = trades
        self.plugins: dict[str, StatementImporterPlugin] = {}

    @property
    def kohle(self) -> "KohleApp":
        return cast("KohleApp", self.app)

    def compose(self) -> ComposeResult:
        with Vertical(id="import-form"):
            yield Label("Import trades" if self.trades else "Import a statement", id="import-title")
            yield Label("plugin")
            yield Select([], id="import-plugin", prompt="no plugins")
            yield Label("cash account")
            yield Input(id="import-cash")
            if self.trades:
                yield Label("instrument account")
                yield Input(id="import-instrument")
            yield Label("file")
            yield Input(id="import-file", placeholder="path to the statement")
            yield Static("right completes a suggestion", id="import-hint")
            with Horizontal(id="import-actions"):
                yield Button("Import", id="import-button")
            yield Static("", id="import-error")

    @property
    def _select(self) -> Select[str]:
        return self.query_one("#import-plugin", Select)

    def _input(self, field: str) -> Input:
        return self.query_one(f"#import-{field}", Input)

    def on_mount(self) -> None:
        # Loaded each time the dialog opens, so a fresh install shows.
        self.plugins = load_plugins()
        names = sorted(self.plugins)
        self._select.set_options([(name, name) for name in names])
        if names:
            self._select.value = names[0]
        self._select.disabled = not names
        self.query_one("#import-button", Button).disabled = not names
        if not names:
            self._show_error(NO_PLUGINS)
        accounts = self.kohle.read(lambda: ListAccount(self.kohle.make_session()).execute())
        suggester = SuggestFromList([a.name for a in accounts or []], case_sensitive=False)
        self._input("cash").suggester = suggester
        if self.trades:
            self._input("instrument").suggester = suggester
        self._input("file").suggester = PathSuggester()
        self._input("cash").focus()

    def _show_error(self, text: str) -> None:
        self.query_one("#import-error", Static).update(text)
        self.kohle.say(text, error=True)

    def _submit(self) -> None:
        plugin = self._select.value
        cash = self._input("cash").value.strip()
        instrument = self._input("instrument").value.strip() if self.trades else ""
        (
            parse_path("file", self._input("file").value)
            .map(
                lambda path: self.kohle.write(
                    lambda: import_statement_file(
                        self.kohle.make_session,
                        self.plugins,
                        plugin if isinstance(plugin, str) else "",
                        path,
                        cash,
                        instrument or None,
                    ),
                    said=import_done_text,
                )
            )
            .map(self._finish)
            .map_err(lambda err: self._show_error(str(err)))
        )

    def _finish(self, error: Exception | None) -> None:
        if error is None:
            self.dismiss()
        else:
            self.query_one("#import-error", Static).update(str(error))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._submit()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if event.input.id == "import-file":
            self._submit()
