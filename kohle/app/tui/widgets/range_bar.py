from collections.abc import Callable
from datetime import date
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar, cast

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.message import Message
from textual.widgets import Input, Label

from kohle.app.parsing import ParseError, parse_date
from kohle.app.tui.widgets.date_picker import CalendarPopup
from kohle.core.result import Result

if TYPE_CHECKING:
    from kohle.app.tui.tui import KohleApp


class RangeBar(Horizontal):
    """Two typed date fields. It posts the typed text and the view's `check_range`
    decides whether it is a range; a refusal comes back through `refuse`. Only
    the calendar parses, to open on the field's date. `down` in a field opens a calendar that dims the days
    `check_range` would refuse."""

    DEFAULT_CSS = """
    RangeBar { height: 3; }
    RangeBar Label { padding: 1 1 0 0; }
    RangeBar Input { width: 18; margin-right: 2; }
    RangeBar Input.-refused, RangeBar Input.-refused:focus { border: tall ansi_red; color: ansi_red; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("down", "calendar", "Open the calendar", show=False),
    ]

    class Applied(Message):
        def __init__(self, start: str, end: str, field: str) -> None:
            super().__init__()
            self.start = start
            self.end = end
            self.field = field

    class Cancelled(Message):
        pass

    def __init__(
        self, check_range: Callable[[str, str], Result[Any, Any]], start_placeholder: str = "YYYY-MM-DD"
    ) -> None:
        super().__init__()
        self.check_range = check_range
        self.applied: tuple[date | None, date] | None = None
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
        self.applied = (start, end)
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

    def action_calendar(self) -> None:
        field, box = ("from", self.start_input) if self.start_input.has_focus else ("to", self.end_input)
        applied = None if self.applied is None else self.applied[0 if field == "from" else 1]

        def open_at(day: date) -> None:
            popup = CalendarPopup(field, day, partial(self._refusal, field), box)
            self.app.push_screen(popup, partial(self._picked, field))

        parse_date(field, box.value).map(open_at).map_err(
            lambda _: open_at(applied or date.today())  # noqa: DTZ011 - the user's local date, by design
        )

    def _refusal(self, field: str, day: date) -> Exception | None:
        """Why applying `day` in `field` would be refused, given the other
        field's text now. A parse error is the other field's: it bounds nothing."""
        start, end = (
            (day.isoformat(), self.end_input.value) if field == "from" else (self.start_input.value, day.isoformat())
        )
        found: list[Exception] = []
        self.check_range(start, end).map_err(found.append)
        return next((error for error in found if not isinstance(error, ParseError)), None)

    def _picked(self, field: str, day: date | None) -> None:
        if day is None:
            return
        target = self.start_input if field == "from" else self.end_input
        target.value = day.isoformat()
        target.focus()
        self.post_message(self.Applied(self.start_input.value, self.end_input.value, field))
