from datetime import date
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.message import Message
from textual.widgets import Input, Label


class RangeBar(Horizontal):
    """Two typed date fields. It parses nothing: it posts the typed text for
    the view to parse and query."""

    DEFAULT_CSS = """
    RangeBar { height: 3; }
    RangeBar Label { padding: 1 1 0 0; }
    RangeBar Input { width: 14; margin-right: 2; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel", show=False)]

    class Applied(Message):
        def __init__(self, start: str, end: str) -> None:
            super().__init__()
            self.start = start
            self.end = end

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
        self.start_input.value = "" if start is None else start.isoformat()
        self.end_input.value = end.isoformat()

    def focus_start(self) -> None:
        self.start_input.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.post_message(self.Applied(self.start_input.value, self.end_input.value))

    def action_cancel(self) -> None:
        self.post_message(self.Cancelled())
