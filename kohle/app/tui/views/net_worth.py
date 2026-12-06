from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from rich.console import RenderableType
from rich.text import Text
from sqlalchemy.orm import Session
from textual.app import ComposeResult
from textual.widgets import Static

from kohle.app.parsing import DEFAULT_MAX_AGE_DAYS
from kohle.app.texts import OWN_ACCOUNTS, RECEIVABLES, estimates_line, market_status
from kohle.app.tui.colours import ESTIMATE
from kohle.app.tui.views import View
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
    Subtotal,
    ValuedBalance,
    ValuedNetWorth,
    ValuedNetWorthReport,
    row_kind,
)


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


class NetWorthView(View):
    TABLES = (holdings_table, subtotals_table)

    DEFAULT_CSS = """
    NetWorthView #strip { height: auto; }
    NetWorthView #holdings { height: 2fr; }
    NetWorthView #subtotals { height: 1fr; }
    """

    def compose(self) -> ComposeResult:
        self.strip = Static("", id="strip")
        self.holdings = TableEditor(holdings_table(self.make_session))
        self.subtotals = TableEditor(subtotals_table(self.make_session))
        self.holdings.id = "holdings"
        self.subtotals.id = "subtotals"
        yield self.strip
        yield self.holdings
        yield self.subtotals

    def reload(self) -> None:
        today = date.today()  # noqa: DTZ011 - the user's local date, by design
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

    def focus_table(self) -> None:
        self.holdings.focus_table()
