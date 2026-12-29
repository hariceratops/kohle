from collections.abc import Callable, Sequence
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

from kohle.app.parsing import ParseError, RangeError, history_range
from kohle.app.texts import OWN_ACCOUNTS, RECEIVABLES, estimates_line, market_status
from kohle.app.tui.colours import ESTIMATE
from kohle.app.tui.ranges import typed_range
from kohle.app.tui.views import View
from kohle.app.tui.widgets.charts.line_chart import LineChart, LinePoint, LineSeries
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
from kohle.domain.models import UnitKind
from kohle.use_cases.prices import Fresh, Stale
from kohle.use_cases.reporting import (
    DEFAULT_MAX_AGE_DAYS,
    HistoryRow,
    NetWorthHistory,
    Subtotal,
    ValuedBalance,
    ValuedNetWorth,
    ValuedNetWorthReport,
    row_kind,
)
from kohle.use_cases.sampling import Role


@dataclass(frozen=True, slots=True)
class HoldingRow:
    key: str
    section: str
    unit: str
    quantity: Decimal
    price: Decimal | None
    price_places: int
    quoted_in: str | None
    price_date: date | None
    market_value: Decimal
    at_cost: Decimal
    flag: str | None
    estimated: bool


def _holding_row(section: str, row: ValuedBalance) -> HoldingRow:
    price = price_date = quoted_in = None
    match row.close:
        case Fresh(c) | Stale(c):
            price, price_date, quoted_in = c.price, c.price_date, c.currency
    status = market_status(row)
    estimated = status is not None and status != "fresh"
    unit = row.balance.unit_identifier
    return HoldingRow(
        key=f"{section}/{unit}",
        section=section,
        unit=unit,
        quantity=row.balance.quantity,
        price=price,
        # A currency's own price is a rate such as 0.0104, which 2 places would hide.
        price_places=8 if row_kind(row) is UnitKind.currency else 2,
        quoted_in=quoted_in,
        price_date=price_date,
        market_value=row.market_value,
        at_cost=row.balance.at_cost,
        flag=status if estimated else None,
        estimated=estimated,
    )


def holding_rows(report: ValuedNetWorthReport) -> list[HoldingRow]:
    return [
        *(_holding_row(OWN_ACCOUNTS, r) for r in report.own),
        *(_holding_row(RECEIVABLES, r) for r in report.receivables),
    ]


def _amber_if_estimated(row: HoldingRow, text: str) -> RenderableType:
    return Text(text, style=ESTIMATE) if row.estimated else text


def holdings_table(
    make_session: Callable[[], Session],
) -> Result[TableController[HoldingRow], TableEditorBuildFailed]:
    columns = [
        "section", "unit", "quantity", "price", "quoted_in", "price_date", "market_value", "at_cost", "flag",
    ]
    return (
        TableControllerBuilder.for_model(HoldingRow, key="key")
        .edit_policy(
            EditPolicyBuilder.for_model(HoldingRow)
            .visible(columns)
            .headers({
                "quoted_in": "quoted in",
                "price_date": "price date",
                "market_value": "market value",
                "at_cost": "at cost",
            })
            .render("quantity", lambda row: f"{row.quantity.normalize():f}")
            .render("price", lambda row: "-" if row.price is None else f"{row.price:.{row.price_places}f}")
            .render("market_value", lambda row: _amber_if_estimated(row, f"{row.market_value:.2f}"))
            .render("at_cost", lambda row: f"{row.at_cost:.2f}")
            .render("flag", lambda row: _amber_if_estimated(row, row.flag or "-"))
            .readonly(columns)
            .build()
        )
        .build(make_session)
    )


def subtotals_table(
    make_session: Callable[[], Session],
) -> Result[TableController[Subtotal], TableEditorBuildFailed]:
    columns = ["currency", "native", "euro"]
    return (
        TableControllerBuilder.for_model(Subtotal, key="currency")
        .edit_policy(
            EditPolicyBuilder.for_model(Subtotal)
            .visible(columns)
            .headers({"native": "market value", "euro": "in EUR"})
            .render("native", lambda row: "-" if row.native is None else f"{row.native:.2f}")
            .render("euro", lambda row: f"{row.euro:.2f}")
            .readonly(columns)
            .build()
        )
        .build(make_session)
    )


def summary_strip(report: ValuedNetWorthReport, today: date) -> Text:
    estimates = report.estimates
    strip = Text(
        f"Net worth {report.net_worth_at_market:.2f} at market · {report.at_cost.net_worth_at_cost:.2f} at cost"
        f" · as of {today.isoformat()} · "
    )
    strip.append(estimates_line(estimates), style=ESTIMATE if estimates.estimated else "")
    return strip


def history_series(rows: Sequence[HistoryRow]) -> tuple[LineSeries, LineSeries]:
    market = LineSeries(
        [
            LinePoint(r.on, r.report.net_worth_at_market, ESTIMATE if r.report.estimates.estimated else "")
            for r in rows
        ],
        "",
    )
    cost = LineSeries([LinePoint(r.on, r.report.at_cost.net_worth_at_cost, "dim") for r in rows], "dim")
    return market, cost


def history_summary(rows: Sequence[HistoryRow], role: Role | None) -> Text:
    first, last = rows[0], rows[-1]
    low = min(rows, key=lambda r: r.report.net_worth_at_market)
    high = max(rows, key=lambda r: r.report.net_worth_at_market)

    def value(row: HistoryRow) -> str:
        return f"{row.report.net_worth_at_market:.2f}"

    summary = Text(f"{role.value if role else 'all'} samples")

    def figure(name: str, text: str, *rows_: HistoryRow) -> None:
        estimated = any(r.report.estimates.estimated for r in rows_)
        summary.append(f" · {name} ")
        summary.append(text, style=ESTIMATE if estimated else "")

    figure("first", f"{value(first)} ({first.on.isoformat()})", first)
    figure("last", f"{value(last)} ({last.on.isoformat()})", last)
    change = last.report.net_worth_at_market - first.report.net_worth_at_market
    figure("change", f"{change:+.2f}", first, last)
    figure("min", f"{value(low)} ({low.on.isoformat()})", low)
    figure("max", f"{value(high)} ({high.on.isoformat()})", high)
    return summary


NO_SAMPLES = "No net-worth samples in this range"
_ROLES: tuple[Role | None, ...] = (None, *Role)


class NetWorthView(View):
    TABLES = (holdings_table, subtotals_table)

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("f", "edit_range", "Range"),
        Binding("s", "cycle_role", "Samples"),
        Binding("v", "show_chart", "Chart"),
        Binding("v", "show_table", "Table"),
    ]

    COMMANDS: ClassVar[tuple[tuple[str, str, str], ...]] = (
        ("Net worth chart", "Show net worth over time", "show_chart"),
        ("Net worth table", "Show the holdings as a table", "show_table"),
        ("Net worth sample dates", "Cycle the chart through all, mid-month and salary samples", "cycle_role"),
    )

    DEFAULT_CSS = """
    NetWorthView ContentSwitcher { height: 1fr; }
    NetWorthView #snapshot, NetWorthView #history { height: 1fr; }
    NetWorthView #strip { height: auto; }
    NetWorthView #holdings { height: 2fr; }
    NetWorthView #subtotals { height: 1fr; }
    NetWorthView #history-summary { height: auto; }
    """

    def __init__(self, make_session: Callable[[], Session]) -> None:
        super().__init__(make_session)
        # None until first loaded: "today" is read then, not at import.
        self.history: tuple[date | None, date] | None = None
        self.role: Role | None = None
        self.charted = False

    def compose(self) -> ComposeResult:
        self.strip = Static("", id="strip")
        self.holdings = TableEditor(holdings_table(self.make_session))
        self.subtotals = TableEditor(subtotals_table(self.make_session))
        self.holdings.id = "holdings"
        self.subtotals.id = "subtotals"
        self.bar = RangeBar(self.check_range, start_placeholder="earliest")
        self.summary = Static("", id="history-summary")
        self.chart = LineChart(hint="v shows the table.")
        with ContentSwitcher(initial="history" if self.charted else "snapshot"):
            with Vertical(id="snapshot"):
                yield self.strip
                yield self.holdings
                yield self.subtotals
            with Vertical(id="history"):
                yield self.bar
                yield self.summary
                yield self.chart

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "show_chart":
            return not self.charted
        if action in ("show_table", "edit_range", "cycle_role"):
            return self.charted
        return True

    def action_show_chart(self) -> None:
        self._switch(True)

    def action_show_table(self) -> None:
        self._switch(False)

    def action_cycle_role(self) -> None:
        self._show(True)
        self.role = _ROLES[(_ROLES.index(self.role) + 1) % len(_ROLES)]
        self.reload()
        self.focus_table()

    def _show(self, charted: bool) -> None:
        self.charted = charted
        self.query_one(ContentSwitcher).current = "history" if charted else "snapshot"
        self.refresh_bindings()

    def _switch(self, charted: bool) -> None:
        self._show(charted)
        self.reload()
        self.focus_table()

    def _today(self) -> date:
        return date.today()  # noqa: DTZ011 - the user's local date, by design

    def _applied(self) -> tuple[date | None, date]:
        if self.history is None:
            self.history = (None, self._today())
        return self.history

    def reload(self) -> None:
        if self.charted:
            start, end = self._applied()
            self.bar.show(start, end)
            self._query_history(start, end)
        else:
            self._query_snapshot()

    def _query_snapshot(self) -> None:
        today = self._today()
        report = self.kohle.read(lambda: ValuedNetWorth(self.make_session()).execute(today, DEFAULT_MAX_AGE_DAYS))
        if report is None:
            self.strip.update("Net worth")
            self.holdings.show([])
            self.subtotals.show([])
            self.subtotals.display = False
            return
        self.strip.update(summary_strip(report, today))
        self.holdings.show(holding_rows(report))
        self.subtotals.show(report.subtotals)
        self.subtotals.display = bool(report.subtotals)

    def _query_history(self, start: date | None, end: date) -> bool:
        report = self.kohle.read(
            lambda: NetWorthHistory(self.make_session()).execute(
                start, end, DEFAULT_MAX_AGE_DAYS, self.role, calendars=self.kohle.calendars
            )
        )
        if report is None:
            self.summary.update("")
            self.chart.show([], NO_SAMPLES)
            return False
        rows = report.rows
        self.summary.update(history_summary(rows, self.role))
        self.chart.show(history_series(rows), NO_SAMPLES)
        return True

    def focus_table(self) -> None:
        if self.charted:
            self.chart.focus()
        else:
            self.holdings.focus_table()

    def action_edit_range(self) -> None:
        self.bar.focus_start()

    def check_range(self, start: str, end: str) -> Result[tuple[date | None, date], ParseError | RangeError]:
        return typed_range(start, end, lambda first, last: history_range(first, last, self._today()))

    def on_range_bar_applied(self, event: RangeBar.Applied) -> None:
        event.stop()
        # The Results are chained, not opened: only `KohleApp` opens a Result.
        self.check_range(event.start, event.end).map(self._apply).map_err(
            lambda err: self.bar.refuse(err, event.field)
        )

    def _apply(self, span: tuple[date | None, date]) -> None:
        if self._query_history(*span):
            self.history = span
        self.bar.show(*span)
        self.focus_table()

    def on_range_bar_cancelled(self, event: RangeBar.Cancelled) -> None:
        event.stop()
        self.bar.show(*self._applied())
        self.focus_table()
