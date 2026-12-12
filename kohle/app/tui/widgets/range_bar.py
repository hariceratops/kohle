from datetime import date
from typing import TYPE_CHECKING, ClassVar, cast

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.message import Message
from textual.widgets import Input, Label

from kohle.app.parsing import ParseError

if TYPE_CHECKING:
    from kohle.app.tui.tui import KohleApp


class RangeBar(Horizontal):
    """Two typed date fields. It parses nothing: it posts the typed text, and
    the view's `check_range` decides; a refusal comes back through `refuse`."""

    DEFAULT_CSS = """
    RangeBar { height: 3; }
    RangeBar Label { padding: 1 1 0 0; }
    RangeBar Input { width: 14; margin-right: 2; }
    RangeBar Input.-refused, RangeBar Input.-refused:focus { border: tall ansi_red; color: ansi_red; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel", show=False)]

    class Applied(Message):
        def __init__(self, start: str, end: str, field: str) -> None:
            super().__init__()
            self.start = start
            self.end = end
            self.field = field

    class Cancelled(Message):
        pass

    def __init__(self, start_placeholder: str = "YYYY-MM-DD") -> None:
        super().__init__()
        self.start_placeholder = start_placeholder

    def compose(self) -> ComposeResult:
        yield Label("from")
        yield Input(id="range-from", placeholder=self.start_placeholder)
        yield Label("to")
        yield Input(id="range-to", placeholder="YYYY-MM-DD")

    @property
    def start_input(self) -> Input:
        return self.query_one("#range-from", Input)

    @property
    def end_input(self) -> Input:
        return self.query_one("#range-to", Input)

    def show(self, start: date | None, end: date) -> None:
        self._clear_refused()
        self.start_input.value = "" if start is None else start.isoformat()
        self.end_input.value = end.isoformat()

    def _clear_refused(self) -> None:
        self.start_input.remove_class("-refused")
        self.end_input.remove_class("-refused")

    def refuse(self, error: Exception, field: str) -> None:
        """Mark the field the refusal is about and show the message."""
        self._clear_refused()
        about = error.field if isinstance(error, ParseError) else field
        (self.start_input if about == "from" else self.end_input).add_class("-refused")
        cast("KohleApp", self.app).say(str(error), error=True)

    def focus_start(self) -> None:
        self.start_input.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        field = "from" if event.input is self.start_input else "to"
        self.post_message(self.Applied(self.start_input.value, self.end_input.value, field))

    def action_cancel(self) -> None:
        self.post_message(self.Cancelled())
