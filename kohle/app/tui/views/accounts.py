from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import ClassVar

from sqlalchemy.orm import Session
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.timer import Timer

from kohle.app.texts import moved_account_text, renamed_account_text, set_iban_text
from kohle.app.tui.views import View
from kohle.app.tui.views.statement import StatementPane, statement_table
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
from kohle.domain.models import AccountType
from kohle.use_cases.accounts import (
    AccountRow,
    ListAccount,
    MoveAccount,
    RenameAccount,
    SetAccountIban,
)
from kohle.use_cases.edits import Edited

TOP_LEVEL = "(top level)"

# Holding j or k must not read a statement per row passed.
FOLLOW_DELAY = 0.15

TREE_SHARE = 30
RESIZE_STEP = 5
MIN_SHARE, MAX_SHARE = 15, 70


_GROUPS = (
    (AccountType.income, "Income"),
    (AccountType.asset, "Assets"),
    (AccountType.liability, "Liabilities"),
    (AccountType.expense, "Expenses"),
)


def is_heading(row: AccountRow) -> bool:
    return row.id < 0


def grouped(rows: Sequence[AccountRow]) -> list[AccountRow]:
    """A heading per type, in order, with that type's top-level accounts under
    it. The tree keeps the order it is given within each parent, so the
    accounts are sorted by name. A heading has a negative id and is no account."""
    headings = {kind: AccountRow(-(i + 1), title, kind, None, None, None) for i, (kind, title) in enumerate(_GROUPS)}
    used = {row.type for row in rows if row.parent_id is None}
    placed = [
        replace(row, parent_id=headings[row.type].id) if row.parent_id is None else row
        for row in sorted(rows, key=lambda row: row.name.casefold())
    ]
    return [*(headings[kind] for kind, _ in _GROUPS if kind in used), *placed]


def renamed_said(row: AccountRow, edited: Edited[str], shown: str) -> str:
    return renamed_account_text(edited)


def iban_said(row: AccountRow, edited: Edited[str | None], shown: str) -> str:
    return set_iban_text(row.name, edited)


def moved_said(row: AccountRow, edited: Edited[int | None], shown: str) -> str:
    return moved_account_text(row.name, None if edited.after is None else shown, edited.changed)


def parent_choices(rows: Sequence[AccountRow], row: AccountRow) -> list[tuple[str, int | None]]:
    # Which parents are allowed is `MoveAccount`'s rule; only the account itself is left out.
    return [(TOP_LEVEL, None), *((r.name, r.id) for r in rows if r.id != row.id and not is_heading(r))]


def accounts_table(
    make_session: Callable[[], Session],
) -> Result[TableController[AccountRow], TableEditorBuildFailed]:
    return (
        TableControllerBuilder.for_model(AccountRow, key="id")
        .tree(parent="parent_id")
        .edit_policy(
            EditPolicyBuilder.for_model(AccountRow)
            .visible(["name", "type", "iban"])
            .headers({"name": "account", "iban": "IBAN"})
            .render("type", lambda row: row.type.value)
            .readonly(["type"])
            .build()
        )
        .editor("name", ColumnEditorBuilder.for_use_case(RenameAccount, AccountRow, key="id", said=renamed_said).build())
        .editor(
            "iban",
            ColumnEditorBuilder.for_use_case(SetAccountIban, AccountRow, key="id", said=iban_said).clearable().build(),
        )
        .editor(
            "parent_id",
            ColumnEditorBuilder.for_use_case(MoveAccount, AccountRow, key="id", said=moved_said)
            .choices(parent_choices)
            .build(),
        )
        .build(make_session)
    )


class AccountsView(View):
    TABLES = (accounts_table, statement_table)

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("h,left", "pane('left')", "Accounts pane"),
        Binding("l,right", "pane('right')", "Lines pane"),
        Binding("m", "move", "Move"),
        Binding("less_than_sign", f"resize({-RESIZE_STEP})", "Narrow tree"),
        Binding("greater_than_sign", f"resize({RESIZE_STEP})", "Widen tree"),
        Binding("f", "edit_range", "Range"),
        Binding("left_square_bracket", "shift(False)", "Earlier"),
        Binding("right_square_bracket", "shift(True)", "Later"),
    ]

    DEFAULT_CSS = """
    AccountsView > Horizontal { height: 1fr; }
    """

    def __init__(self, make_session: Callable[[], Session]) -> None:
        super().__init__(make_session)
        self._follow: Timer | None = None
        self._share = TREE_SHARE
        self._placed = False

    def compose(self) -> ComposeResult:
        self.accounts = TableEditor(accounts_table(self.make_session))
        self.accounts.id = "accounts-tree"
        self.accounts.styles.width = f"{self._share}%"
        self.accounts.fixed = is_heading
        self.pane = StatementPane(self.make_session)
        with Horizontal():
            yield self.accounts
            yield self.pane

    def reload(self) -> None:
        rows = self.kohle.read(lambda: ListAccount(self.make_session()).execute())
        self.accounts.show(grouped(rows or []))
        if not self._placed and self.accounts.grid.row_count > 1:
            # Open on the first account, not on the heading above it.
            self._placed = True
            self.accounts.grid.move_cursor(row=1)
        self._stop_follow()
        self.pane.reload(self._account())

    def _account(self) -> AccountRow | None:
        row = self.accounts.chosen_row()
        return None if row is None or is_heading(row) else row

    def focus_table(self) -> None:
        self.accounts.focus_table()

    def action_pane(self, side: str) -> None:
        (self.accounts if side == "left" else self.pane).focus_table()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "move":
            return self.accounts.grid.has_focus
        return True

    def action_resize(self, step: int) -> None:
        self._share = min(MAX_SHARE, max(MIN_SHARE, self._share + step))
        self.accounts.styles.width = f"{self._share}%"

    def action_move(self) -> None:
        self.accounts.edit_column("parent_id", "parent")

    def action_edit_range(self) -> None:
        self.pane.edit_range()

    def action_shift(self, forward: bool) -> None:
        self.pane.shift(forward)

    def _stop_follow(self) -> None:
        if self._follow is not None:
            self._follow.stop()
            self._follow = None

    def on_table_editor_highlighted(self, event: TableEditor.Highlighted) -> None:
        if event.control is not self.accounts:
            return
        self._stop_follow()
        shown = None if self.pane.account is None else str(self.pane.account.id)
        if event.key != shown:
            self._follow = self.set_timer(FOLLOW_DELAY, self.follow_cursor)

    def follow_cursor(self) -> None:
        self._follow = None
        if self.display:
            self.pane.show_account(self._account())
