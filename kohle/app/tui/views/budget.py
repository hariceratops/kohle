from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import ClassVar

from rich.console import RenderableType
from rich.text import Text
from sqlalchemy.orm import Session
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.widgets import ContentSwitcher, Static

from kohle.app.parsing import ParseError, RangeError, budget_range
from kohle.app.texts import budget_note
from kohle.app.tui.colours import ERROR
from kohle.app.tui.ranges import typed_range
from kohle.app.tui.views import View
from kohle.app.tui.widgets.charts.bar_chart import BarChart, BarRow, Tick
from kohle.app.tui.widgets.range_bar import RangeBar
from kohle.app.tui.widgets.table_editor.table_controller import (
    TableController,
    TableControllerBuilder,
)
from kohle.app.tui.widgets.table_editor.table_edit_policy import EditPolicyBuilder
from kohle.app.tui.widgets.table_editor.table_editor import TableEditor
from kohle.app.tui.widgets.table_editor.table_editor_build_errors import (
    TableEditorBuildFailed,
)
from kohle.core.result import Result
from kohle.use_cases.budgeting import BudgetReport, BudgetRow, QueryBudget


@dataclass(frozen=True, slots=True)
class BudgetLine:
    key: str
    account: str
    start: date
    end: date
    cap: Decimal | None
    spent: Decimal
    over: Decimal | None
    note: str | None
    is_over: bool


def budget_lines(report: BudgetReport, start: date, end: date) -> list[BudgetLine]:
    lines = [
        BudgetLine(
            key=f"{row.account}/{row.period.start.isoformat()}",
            account=row.account,
            start=row.period.start,
            end=row.period.end,
            cap=row.period.cap,
            spent=row.spent,
            over=row.over,
            note=budget_note(row),
            is_over=row.is_over,
        )
        for row in report.rows
    ]
    for label, spent in (("Unclassified Expense", report.unclassified), ("(uncapped)", report.uncapped)):
        lines.append(BudgetLine(label, label, start, end, None, spent, None, None, False))
    return lines


def _red_if_over(line: BudgetLine, text: str) -> RenderableType:
    return Text(text, style=ERROR) if line.is_over else text


def _money(value: Decimal | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def budget_table(
    make_session: Callable[[], Session],
) -> Result[TableController[BudgetLine], TableEditorBuildFailed]:
    columns = ["account", "start", "end", "cap", "spent", "over", "note"]
    return (
        TableControllerBuilder.for_model(BudgetLine, key="key")
        .edit_policy(
            EditPolicyBuilder.for_model(BudgetLine)
            .visible(columns)
            .headers({"start": "from", "end": "to", "over": "over/under"})
            .render("cap", lambda line: _money(line.cap))
            .render("spent", lambda line: _money(line.spent))
            .render("over", lambda line: _red_if_over(line, _money(line.over)))
            .render("note", lambda line: _red_if_over(line, line.note or "-"))
            .readonly(columns)
            .build()
        )
        .build(make_session)
    )


def summary_strip(report: BudgetReport, start: date, end: date) -> Text:
    spent = sum((row.spent for row in report.rows), Decimal(0))
    capped = sum((row.period.cap for row in report.rows), Decimal(0))
    strip = Text("Spent ")
    strip.append(f"{spent:.2f}", style=ERROR if spent > capped else "")
    strip.append(f" of {capped:.2f} capped, {start.isoformat()} to {end.isoformat()}")
    return strip


OVERSHOOT_TOP = Decimal("1.5")
TICKS = (Tick(Decimal(0), "0"), Tick(Decimal(1), "cap"), Tick(OVERSHOOT_TOP, "150%"))


def budget_bars(report: BudgetReport) -> list[BarRow]:
    def value(row: BudgetRow) -> Decimal:
        if row.period.cap == 0:
            return OVERSHOOT_TOP + 1 if row.spent > 0 else Decimal(0)
        return row.spent / row.period.cap

    return [
        BarRow(
            key=f"{row.account}/{row.period.start.isoformat()}",
            name=row.period.start.isoformat(),
            value=value(row),
            label=Text(f"{row.spent:.2f} / {row.period.cap:.2f}"),
            mark=Decimal(1),
            overshoot=f"+{row.over:.2f}" if row.is_over else None,
            note=None if row.day is None else f"day {row.day} of {row.period.days}",
            group=row.account,
        )
        for row in report.rows
    ]


def budget_totals(report: BudgetReport) -> Text:
    return Text(f"Unclassified Expense {report.unclassified:.2f} · (uncapped) {report.uncapped:.2f}")


class BudgetView(View):
    TABLES = (budget_table,)

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("f", "edit_range", "Range"),
        Binding("v", "show_chart", "Chart"),
        Binding("v", "show_table", "Table"),
    ]

    COMMANDS: ClassVar[tuple[tuple[str, str, str], ...]] = (
        ("Budget chart", "Show the budget as bars", "show_chart"),
        ("Budget table", "Show the budget as a table", "show_table"),
    )

    DEFAULT_CSS = """
    BudgetView #strip { height: auto; }
    BudgetView ContentSwitcher { height: 1fr; }
    BudgetView #budget-totals { height: auto; }
    """

    def __init__(self, make_session: Callable[[], Session]) -> None:
        super().__init__(make_session)
        # None until first loaded: "today" is read then, not at import.
        self.range: tuple[date, date] | None = None
        self.charted = False

    def compose(self) -> ComposeResult:
        self.strip = Static("", id="strip")
        self.bar = RangeBar(self.check_range)
        self.table = TableEditor(budget_table(self.make_session))
        self.table.id = "budget-table"
        self.chart = BarChart(hint="v shows the table.")
        self.totals = Static("", id="budget-totals")
        yield self.strip
        yield self.bar
        with ContentSwitcher(initial="budget-chart" if self.charted else "budget-table"):
            yield self.table
            with Vertical(id="budget-chart"):
                yield self.chart
                yield self.totals

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "show_chart":
            return not self.charted
        if action == "show_table":
            return self.charted
        return True

    def action_show_chart(self) -> None:
        self._switch(True)

    def action_show_table(self) -> None:
        self._switch(False)

    def _switch(self, charted: bool) -> None:
        self.charted = charted
        self.query_one(ContentSwitcher).current = "budget-chart" if charted else "budget-table"
        self.refresh_bindings()
        self.focus_table()

    def _today(self) -> date:
        return date.today()  # noqa: DTZ011 - the user's local date, by design

    def _applied(self) -> tuple[date, date]:
        if self.range is None:
            today = self._today()
            self.range = (date(today.year, 1, 1), today)
        return self.range

    def _query(self, start: date, end: date) -> bool:
        report = self.kohle.read(
            lambda: QueryBudget(self.make_session()).execute(start, end, self._today(), calendars=self.kohle.calendars)
        )
        if report is None:
            self.strip.update("Budget")
            self.table.show([])
            self.chart.show([], OVERSHOOT_TOP, TICKS, "")
            self.totals.update("")
            return False
        self.strip.update(summary_strip(report, start, end))
        self.table.show(budget_lines(report, start, end))
        self.chart.show(budget_bars(report), OVERSHOOT_TOP, TICKS, "No cap periods in this range")
        self.totals.update(budget_totals(report))
        return True

    def reload(self) -> None:
        start, end = self._applied()
        self.bar.show(start, end)
        self._query(start, end)

    def focus_table(self) -> None:
        if self.charted:
            self.chart.focus()
        else:
            self.table.focus_table()

    def action_edit_range(self) -> None:
        self.bar.focus_start()

    def check_range(self, start: str, end: str) -> Result[tuple[date, date], ParseError | RangeError]:
        return typed_range(start, end, lambda first, last: budget_range(first, last, self._today()))

    def on_range_bar_applied(self, event: RangeBar.Applied) -> None:
        event.stop()
        # The Results are chained, not opened: only `KohleApp` opens a Result.
        self.check_range(event.start, event.end).map(self._apply).map_err(
            lambda err: self.bar.refuse(err, event.field)
        )

    def _apply(self, span: tuple[date, date]) -> None:
        if self._query(*span):
            self.range = span
        self.bar.show(*span)
        self.focus_table()

    def on_range_bar_cancelled(self, event: RangeBar.Cancelled) -> None:
        event.stop()
        self.bar.show(*self._applied())
        self.focus_table()
