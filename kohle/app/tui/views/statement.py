from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from typing import TYPE_CHECKING, cast

from rich.text import Text
from sqlalchemy.orm import Session
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Static

from kohle.app.parsing import DEFAULT_DAYS, ParseError, parse_date
from kohle.app.texts import set_description_text
from kohle.app.tui.ranges import shifted
from kohle.app.tui.widgets.range_bar import RangeBar
from kohle.app.tui.widgets.table_editor.column_editor import ColumnEditorBuilder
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
from kohle.domain.domain_errors import EndDatePrecedesStartDateError
from kohle.domain.models import AccountType
from kohle.use_cases.accounts import AccountRow
from kohle.use_cases.edits import Edited
from kohle.use_cases.journal import (
    BASE_CURRENCY,
    QueryAccountStatement,
    SetEntryDescription,
    StatementLine,
    period_range,
)
from kohle.use_cases.reporting import QueryRangeBalances, RangeBalances

if TYPE_CHECKING:
    from kohle.app.tui.tui import KohleApp

NO_ACCOUNT = "No account is highlighted"

CORRECTION_PREFIXES = ("Classify: ", "Reclassify: ")

# A debit raises an asset or expense account and lowers the others.
_DEBIT_RAISES = frozenset({AccountType.asset, AccountType.expense})


def signed(line: StatementLine, account_type: AccountType) -> StatementLine:
    raises = line.is_debit == (account_type in _DEBIT_RAISES)
    return line if raises else replace(line, quantity=-line.quantity)


def _as_refusal(err: ParseError | EndDatePrecedesStartDateError) -> ParseError | EndDatePrecedesStartDateError:
    return err


def _without_prefix(description: str) -> str:
    # Classifying posts a correcting entry titled "Classify: <original>"; on
    # the account it lands in, the prefix is noise. Stored text is unchanged.
    for prefix in CORRECTION_PREFIXES:
        if description.startswith(prefix):
            return description.removeprefix(prefix)
    return description


def _widened(err: Exception) -> Exception:
    return err


def default_range(today: date) -> tuple[date, date]:
    # A month-to-date or year-to-date default is empty-length on the 1st.
    return today - timedelta(days=DEFAULT_DAYS - 1), today


def description_said(row: StatementLine, edited: Edited[str], shown: str) -> str:
    return set_description_text(row.entry_id, edited)


def statement_table(
    make_session: Callable[[], Session],
) -> Result[TableController[StatementLine], TableEditorBuildFailed]:
    columns = ["entry_date", "description", "quantity", "unit"]
    return (
        TableControllerBuilder.for_model(StatementLine, key="line_id")
        .edit_policy(
            EditPolicyBuilder.for_model(StatementLine)
            .visible(columns)
            .headers({"entry_date": "date"})
            .render("quantity", lambda row: f"{row.quantity.normalize():+f}")
            .render("description", lambda row: _without_prefix(row.description))
            .readonly([c for c in columns if c != "description"])
            .build()
        )
        .editor(
            "description",
            ColumnEditorBuilder.for_use_case(SetEntryDescription, StatementLine, key="entry_id", said=description_said).build(),
        )
        .build(make_session)
    )


class StatementPane(Vertical):
    """The right pane of Accounts: the lines of the account the tree highlights."""

    DEFAULT_CSS = """
    StatementPane { width: 1fr; border-left: vkey $foreground 30%; }
    StatementPane #top { height: 1; }
    StatementPane #heading { width: 1fr; padding-left: 1; }
    StatementPane #opening, StatementPane #closing { width: auto; padding-right: 1; }
    StatementPane #closing { height: 1; width: 100%; text-align: right; }
    """

    def __init__(self, make_session: Callable[[], Session]) -> None:
        super().__init__(id="accounts-lines")
        self.make_session = make_session
        self.account: AccountRow | None = None
        # None until first loaded: "today" is read then, not at import.
        self.range: tuple[date, date] | None = None

    @property
    def kohle(self) -> "KohleApp":
        return cast("KohleApp", self.app)

    def compose(self) -> ComposeResult:
        self.heading = Static(NO_ACCOUNT, id="heading")
        self.opening = Static("", id="opening")
        self.closing = Static("", id="closing")
        self.bar = RangeBar(self.check_range)
        self.table = TableEditor(statement_table(self.make_session))
        with Horizontal(id="top"):
            yield self.heading
            yield self.opening
        yield self.bar
        yield self.table
        yield self.closing

    def _show_balances(self, balances: RangeBalances | None) -> None:
        for label, widget, amount in (
            ("Opening", self.opening, balances and balances.opening),
            ("Closing", self.closing, balances and balances.closing),
        ):
            widget.update("" if amount is None else f"{label} {amount:,.2f} {BASE_CURRENCY}")

    def _applied(self) -> tuple[date, date]:
        if self.range is None:
            self.range = default_range(date.today())  # noqa: DTZ011 - the user's local date, by design
        return self.range

    def _query(self, account: AccountRow, start: date, end: date) -> bool:
        """Show the statement for the range; a refused load clears the lines."""
        loaded = self.kohle.read(
            lambda: QueryAccountStatement(self.make_session())
            .execute(account.id, start, end)
            .map_err(_widened)
            .and_then(
                lambda statement: QueryRangeBalances(self.make_session())
                .execute(account.id, start, end)
                .map_err(_widened)
                .map(lambda balances: (statement, balances))
            )
        )
        if loaded is None:
            self.heading.update(Text(account.name))
            self.table.show([])
            self._show_balances(None)
            return False
        statement, balances = loaded
        self.heading.update(Text(statement.account))
        self._show_balances(balances)
        self.table.show([signed(line, statement.account_type) for line in statement.lines])
        return True

    def reload(self, account: AccountRow | None) -> None:
        self.bar.show(*self._applied())
        self.show_account(account)

    def show_account(self, account: AccountRow | None) -> None:
        self.account = account
        if account is None:
            self.heading.update(NO_ACCOUNT)
            self.table.show([])
            self._show_balances(None)
            return
        self._query(account, *self._applied())

    def focus_table(self) -> None:
        self.table.focus_table()

    def _apply(self, start: date, end: date) -> None:
        if self.account is None or self._query(self.account, start, end):
            self.range = (start, end)
            self.bar.show(start, end)

    def edit_range(self) -> None:
        self.bar.focus_start()

    def shift(self, forward: bool) -> None:
        # From the applied range, not from unapplied text in the fields.
        self._apply(*shifted(*self._applied(), forward))

    def check_range(
        self, start: str, end: str
    ) -> Result[tuple[date, date], ParseError | EndDatePrecedesStartDateError]:
        return (
            parse_date("from", start)
            .and_then(lambda first: parse_date("to", end).map(lambda last: (first, last)))
            .map_err(_as_refusal)
            .and_then(lambda span: period_range(*span, start, end).map_err(_as_refusal))
        )

    def on_range_bar_applied(self, event: RangeBar.Applied) -> None:
        event.stop()
        # The Results are chained, not opened: only `KohleApp` opens a Result.
        self.check_range(event.start, event.end).map(self._apply_typed).map_err(
            lambda err: self.bar.refuse(err, event.field)
        )

    def _apply_typed(self, span: tuple[date, date]) -> None:
        self._apply(*span)
        self.table.focus_table()

    def on_range_bar_cancelled(self, event: RangeBar.Cancelled) -> None:
        event.stop()
        self.bar.show(*self._applied())
        self.table.focus_table()
