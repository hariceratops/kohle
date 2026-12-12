"""A popup month calendar for a date field. Design
`dev/design/tui-panes-layout.md` §6."""

import calendar
from collections.abc import Callable
from datetime import date, timedelta
from typing import TYPE_CHECKING, ClassVar, cast

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.geometry import Offset, Region, Size
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Static

if TYPE_CHECKING:
    from kohle.app.tui.tui import KohleApp

BOX = Size(24, 10)


def shift_months(day: date, months: int) -> date:
    """The same day `months` away, else that month's last day."""
    year, month0 = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month0 + 1, min(day.day, calendar.monthrange(year, month0 + 1)[1]))


def month_lines(cursor: date, refused: Callable[[date], bool]) -> list[Text]:
    """The cursor's month, Monday first: the title, the weekdays and six week
    rows of 20 columns. Days outside the month are blank; a refused day
    is dim and the cursor day is reversed."""
    lines = [Text(f"{calendar.month_name[cursor.month]} {cursor.year}".center(20)), Text(calendar.weekheader(2))]
    for week in calendar.Calendar(firstweekday=0).monthdayscalendar(cursor.year, cursor.month):
        line = Text()
        for index, number in enumerate(week):
            if index:
                line.append(" ")
            if number == 0:
                line.append("  ")
                continue
            day = cursor.replace(day=number)
            style = " ".join(name for name, on in (("reverse", day == cursor), ("dim", refused(day))) if on)
            line.append(f"{number:2}", style=style)
        lines.append(line)
    blank = Text(" " * 20)
    return [*lines, *[blank] * (8 - len(lines))]


def place(anchor: Region, box: Size, screen: Size) -> Offset:
    """Just under the anchor, else just over it, with x kept on the screen."""
    y = anchor.y + anchor.height
    if y + box.height > screen.height:
        y = max(0, anchor.y - box.height)
    return Offset(max(0, min(anchor.x, screen.width - box.width)), y)


class CalendarPopup(ModalScreen[date | None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("h,left", "move(-1)", "Day back"),
        Binding("l,right", "move(1)", "Day forward"),
        Binding("k,up", "move(-7)", "Week back"),
        Binding("j,down", "move(7)", "Week forward"),
        Binding("left_square_bracket", "months(-1)", "Month back"),
        Binding("right_square_bracket", "months(1)", "Month forward"),
        Binding("left_curly_bracket", "months(-12)", "Year back"),
        Binding("right_curly_bracket", "months(12)", "Year forward"),
        Binding("t", "today", "Today"),
        Binding("enter", "choose", "Choose the day"),
        Binding("escape", "close", "Close"),
    ]

    DEFAULT_CSS = """
    CalendarPopup { background: transparent; }
    CalendarPopup #calendar {
        width: 24; height: 10; border: round $foreground; background: $surface; padding: 0 1;
    }
    """

    def __init__(
        self, field: str, start: date, refusal: Callable[[date], Exception | None], under: Widget
    ) -> None:
        super().__init__()
        self.field = field
        self.cursor = start
        self.refusal = refusal
        self.under = under

    def compose(self) -> ComposeResult:
        box = Static(self._grid(), id="calendar")
        box.border_title = self.field
        yield box

    def _grid(self) -> Text:
        return Text("\n").join(month_lines(self.cursor, lambda day: self.refusal(day) is not None))

    def _place(self) -> None:
        self.query_one("#calendar", Static).styles.offset = place(self.under.region, BOX, self.app.size)

    def on_mount(self) -> None:
        self._place()

    def on_resize(self) -> None:
        self._place()

    def _go(self, new_day: Callable[[], date]) -> None:
        try:
            self.cursor = new_day()
        except (OverflowError, ValueError):
            return
        self.query_one("#calendar", Static).update(self._grid())

    def action_move(self, days: int) -> None:
        self._go(lambda: self.cursor + timedelta(days=days))

    def action_months(self, months: int) -> None:
        self._go(lambda: shift_months(self.cursor, months))

    def action_today(self) -> None:
        self._go(date.today)

    def action_choose(self) -> None:
        refused = self.refusal(self.cursor)
        if refused is not None:
            cast("KohleApp", self.app).say(str(refused), error=True)
            return
        self.dismiss(self.cursor)

    def action_close(self) -> None:
        self.dismiss(None)
