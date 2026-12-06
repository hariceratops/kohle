from collections.abc import Callable

from sqlalchemy.orm import Session
from textual.app import ComposeResult
from textual.suggester import SuggestFromList
from textual.widgets import Button, Input, Label, Select

from kohle.app.importing import import_statement_file
from kohle.app.parsing import parse_path
from kohle.app.texts import NO_PLUGINS, import_done_text
from kohle.app.tui.views import View
from kohle.plugin.importer_plugin import StatementImporterPlugin
from kohle.plugin.plugin_manager import load_plugins
from kohle.use_cases.accounts import ListAccount


class ImportView(View):
    DEFAULT_CSS = """
    ImportView Label { padding: 1 0 0 0; }
    ImportView Button { margin-top: 1; }
    """

    def __init__(self, make_session: Callable[[], Session]) -> None:
        super().__init__(make_session)
        self.plugins: dict[str, StatementImporterPlugin] = {}

    def compose(self) -> ComposeResult:
        yield Label("plugin")
        yield Select([], id="import-plugin", prompt="no plugins")
        yield Label("cash account")
        yield Input(id="import-cash")
        yield Label("instrument account (trades only)")
        yield Input(id="import-instrument")
        yield Label("file")
        yield Input(id="import-file", placeholder="path to the statement")
        yield Button("Import", id="import-button")

    @property
    def _select(self) -> Select[str]:
        return self.query_one("#import-plugin", Select)

    def _input(self, field: str) -> Input:
        return self.query_one(f"#import-{field}", Input)

    def reload(self) -> None:
        # Loaded each time the view is shown, so an install shows after `r`.
        self.plugins = load_plugins()
        previous = self._select.value
        names = sorted(self.plugins)
        self._select.set_options([(name, name) for name in names])
        if names:
            self._select.value = previous if previous in names else names[0]
        self._select.disabled = not names
        self.query_one("#import-button", Button).disabled = not names
        if not names:
            self.kohle.say(NO_PLUGINS)
        accounts = self.kohle.read(lambda: ListAccount(self.make_session()).execute())
        suggester = SuggestFromList([a.name for a in accounts or []], case_sensitive=False)
        self._input("cash").suggester = suggester
        self._input("instrument").suggester = suggester

    def focus_table(self) -> None:
        self._select.focus()

    def _submit(self) -> None:
        plugin = self._select.value
        cash = self._input("cash").value.strip()
        instrument = self._input("instrument").value.strip()
        (
            parse_path("file", self._input("file").value)
            .map(
                lambda path: self.kohle.write(
                    lambda: import_statement_file(
                        self.make_session,
                        self.plugins,
                        plugin if isinstance(plugin, str) else "",
                        path,
                        cash,
                        instrument or None,
                    ),
                    said=import_done_text,
                )
            )
            .map(self._clear_file)
            .map_err(lambda err: self.kohle.say(str(err), error=True))
        )

    def _clear_file(self, error: Exception | None) -> None:
        if error is None:
            self._input("file").value = ""

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._submit()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if event.input.id == "import-file":
            self._submit()
