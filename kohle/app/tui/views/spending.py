"""The Spending screen. Design `dev/design/tui-graphs.md` §5."""

from collections.abc import Callable, Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import ClassVar

from rich.text import Text
from sqlalchemy.orm import Session
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.widgets import Static

from kohle.app.parsing import DEFAULT_DAYS, ParseError, RangeError, spending_range
from kohle.app.texts import NO_SPENDING, net_spending_text, share_text
from kohle.app.tui.ranges import shifted, typed_range
from kohle.app.tui.views import View
from kohle.app.tui.widgets.charts.bar_chart import BarChart, BarRow, Tick
from kohle.app.tui.widgets.range_bar import RangeBar
from kohle.core.result import Result
from kohle.use_cases.spending import QuerySpending, SpendingRow


def spending_bars(level: Sequence[SpendingRow]) -> list[BarRow]:
    return [
        BarRow(
            key=str(row.account_id),
            name=f"{row.name}/" if row.has_children else row.name,
            value=row.spent,
            label=Text("  ".join(filter(None, (f"{row.spent:.2f}", share_text(row.share))))),
        )
        for row in level
        if row.spent >= 0
    ]


def below_zero_text(level: Sequence[SpendingRow]) -> Text | None:
    below = [f"{row.name} {row.spent:.2f}" for row in level if row.spent < 0]
    return Text("Below zero: " + " · ".join(below)) if below else None


def spending_strip(level: Sequence[SpendingRow], start: date, end: date, path: Sequence[str]) -> Text:
    total = sum((row.spent for row in level), Decimal(0))
    where = " › ".join(path) if path else "all categories"
    return Text(f"{net_spending_text(total, start, end)} · {where}")


class SpendingView(View):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("f", "edit_range", "Range"),
        Binding("left_square_bracket", "shift(False)", "Earlier"),
        Binding("right_square_bracket", "shift(True)", "Later"),
        Binding("escape", "up", "Up", show=False),
    ]

    DEFAULT_CSS = """
    SpendingView #strip { height: auto; }
    SpendingView #below-zero { height: auto; }
    """

    def __init__(self, make_session: Callable[[], Session]) -> None:
        super().__init__(make_session)
        # None until first loaded: "today" is read then, not at import.
        self.range: tuple[date, date] | None = None
        self.rows: list[SpendingRow] = []
        self.path: list[tuple[int, str]] = []

    def compose(self) -> ComposeResult:
        self.strip = Static("", id="strip")
        self.bar = RangeBar(self.check_range)
        self.chart = BarChart(hint="", plain_when_small=True)
        self.below = Static("", id="below-zero")
        yield self.strip
        yield self.bar
        yield self.chart
        yield self.below

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "up":
            return bool(self.path)
        return True

    def _today(self) -> date:
        return date.today()  # noqa: DTZ011 - the user's local date, by design

    def _applied(self) -> tuple[date, date]:
        if self.range is None:
            today = self._today()
            self.range = (today - timedelta(days=DEFAULT_DAYS - 1), today)
        return self.range

    def _level(self) -> list[SpendingRow]:
        parent = self.path[-1][0] if self.path else None
        return [row for row in self.rows if row.parent_id == parent]

    def _show(self, start: date, end: date, cursor_key: str | None = None) -> None:
        level = self._level()
        bars = spending_bars(level)
        top = max((bar.value for bar in bars), default=Decimal(0))
        if not level:
            empty = f"No spending under {self.path[-1][1]} in this range" if self.path else NO_SPENDING
        else:
            empty = "No spending above zero in this range"
        self.strip.update(spending_strip(level, start, end, [name for _, name in self.path]))
        self.chart.show(bars, top, (Tick(Decimal(0), "0"), Tick(top, f"{top:.2f}")), empty, cursor_key)
        self.below.update(below_zero_text(level) or "")

    def _query(self, start: date, end: date) -> bool:
        rows = self.kohle.read(lambda: QuerySpending(self.make_session()).execute(start, end))
        if rows is None:
            self.rows = []
            self.strip.update("Spending")
            self.chart.show([], Decimal(0), (), "")
            self.below.update("")
            return False
        self.rows = rows
        self._show(start, end)
        return True

    def reload(self) -> None:
        start, end = self._applied()
        self.bar.show(start, end)
        self._query(start, end)

    def focus_table(self) -> None:
        self.chart.focus()

    def action_edit_range(self) -> None:
        self.bar.focus_start()

    def action_shift(self, forward: bool) -> None:
        # From the applied range, not from unapplied text in the fields.
        self._apply_checked(*shifted(*self._applied(), forward))

    def _apply_checked(self, start: date, end: date) -> None:
        # The Results are chained, not opened: only `KohleApp` opens a Result.
        spending_range(start, end, self._today()).map(self._apply).map_err(
            lambda err: self.kohle.say(str(err), error=True)
        )

    def _apply(self, span: tuple[date, date]) -> None:
        if self._query(*span):
            self.range = span
        self.bar.show(*span)
        self.focus_table()

    def check_range(self, start: str, end: str) -> Result[tuple[date, date], ParseError | RangeError]:
        return typed_range(start, end, lambda first, last: spending_range(first, last, self._today()))

    def on_range_bar_applied(self, event: RangeBar.Applied) -> None:
        event.stop()
        # The Results are chained, not opened: only `KohleApp` opens a Result.
        self.check_range(event.start, event.end).map(self._apply).map_err(
            lambda err: self.bar.refuse(err, event.field)
        )

    def on_range_bar_cancelled(self, event: RangeBar.Cancelled) -> None:
        event.stop()
        self.bar.show(*self._applied())
        self.focus_table()

    def on_bar_chart_chosen(self, event: BarChart.Chosen) -> None:
        event.stop()
        row = next(r for r in self.rows if str(r.account_id) == event.key)
        if not row.has_children:
            self.kohle.say(f"{row.name} has no sub-accounts")
            return
        self.path.append((row.account_id, row.name))
        first = next((bar.key for bar in spending_bars(self._level())), None)
        self._show(*self._applied(), cursor_key=first)
        self.refresh_bindings()

    def action_up(self) -> None:
        came_from, _ = self.path.pop()
        self._show(*self._applied(), cursor_key=str(came_from))
        self.refresh_bindings()
