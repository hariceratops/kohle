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
from textual.widgets import Static

from kohle.app.parsing import ParseError, RangeError, budget_range, parse_date
from kohle.app.texts import budget_note
from kohle.app.tui.colours import ERROR
from kohle.app.tui.views import View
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
from kohle.use_cases.budgeting import BudgetReport, QueryBudget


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


def _typed(field: str, text: str) -> Result[date | None, ParseError | RangeError]:
    # An emptied field means its default.
    if not text.strip():
        return Result.ok(None)
    return parse_date(field, text.strip()).map(_as_optional).map_err(_as_refusal)


def _window(start: date | None, end: date | None, today: date) -> Result[tuple[date, date], ParseError | RangeError]:
    return budget_range(start, end, today).map_err(_as_refusal)


def _as_optional(day: date) -> date | None:
    return day


def _as_refusal(err: ParseError | RangeError) -> ParseError | RangeError:
    return err


class BudgetView(View):
    TABLES = (budget_table,)

    BINDINGS: ClassVar[list[BindingType]] = [Binding("f", "edit_range", "Range")]

    DEFAULT_CSS = "BudgetView #strip { height: auto; }"

    def __init__(self, make_session: Callable[[], Session]) -> None:
        super().__init__(make_session)
        # None until first loaded: "today" is read then, not at import.
        self.range: tuple[date, date] | None = None

    def compose(self) -> ComposeResult:
        self.strip = Static("", id="strip")
        self.bar = RangeBar()
        self.table = TableEditor(budget_table(self.make_session))
        yield self.strip
        yield self.bar
        yield self.table

    def _today(self) -> date:
        return date.today()  # noqa: DTZ011 - the user's local date, by design

    def _applied(self) -> tuple[date, date]:
        if self.range is None:
            today = self._today()
            self.range = (date(today.year, 1, 1), today)
        return self.range

    def _query(self, start: date, end: date) -> bool:
        report = self.kohle.read(lambda: QueryBudget(self.make_session()).execute(start, end, self._today()))
        if report is None:
            self.strip.update("Budget")
            self.table.show([])
            return False
        self.strip.update(summary_strip(report, start, end))
        self.table.show(budget_lines(report, start, end))
        return True

    def reload(self) -> None:
        start, end = self._applied()
        self.bar.show(start, end)
        self._query(start, end)

    def focus_table(self) -> None:
        self.table.focus_table()

    def action_edit_range(self) -> None:
        self.bar.focus_start()

    def on_range_bar_applied(self, event: RangeBar.Applied) -> None:
        event.stop()
        # The Results are chained, not opened: only `KohleApp` opens a Result.
        (
            _typed("from", event.start)
            .and_then(lambda start: _typed("to", event.end).map(lambda end: (start, end)))
            .and_then(lambda span: _window(*span, self._today()))
            .map(self._apply)
            .map_err(lambda err: self.kohle.say(str(err), error=True))
        )

    def _apply(self, span: tuple[date, date]) -> None:
        if self._query(*span):
            self.range = span
        self.bar.show(*span)
        self.table.focus_table()

    def on_range_bar_cancelled(self, event: RangeBar.Cancelled) -> None:
        event.stop()
        self.bar.show(*self._applied())
        self.table.focus_table()
