from collections.abc import Callable, Sequence

from sqlalchemy.orm import Session
from textual.app import ComposeResult

from kohle.app.texts import moved_account_text, renamed_account_text, set_iban_text
from kohle.app.tui.views import View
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
from kohle.use_cases.accounts import (
    AccountRow,
    ListAccount,
    MoveAccount,
    RenameAccount,
    SetAccountIban,
)
from kohle.use_cases.edits import Edited

TOP_LEVEL = "(top level)"


def renamed_said(row: AccountRow, edited: Edited[str], shown: str) -> str:
    return renamed_account_text(edited)


def iban_said(row: AccountRow, edited: Edited[str | None], shown: str) -> str:
    return set_iban_text(row.name, edited)


def moved_said(row: AccountRow, edited: Edited[int | None], shown: str) -> str:
    return moved_account_text(row.name, None if edited.after is None else shown, edited.changed)


def parent_choices(rows: Sequence[AccountRow], row: AccountRow) -> list[tuple[str, int | None]]:
    # Which parents are allowed is `MoveAccount`'s rule; only the account itself is left out.
    return [(TOP_LEVEL, None), *((r.name, r.id) for r in rows if r.id != row.id)]


def accounts_table(
    make_session: Callable[[], Session],
) -> Result[TableController[AccountRow], TableEditorBuildFailed]:
    return (
        TableControllerBuilder.for_model(AccountRow, key="id")
        .tree(parent="parent_id")
        .edit_policy(
            EditPolicyBuilder.for_model(AccountRow)
            .visible(["name", "type", "iban", "parent_id"])
            .headers({"name": "account", "iban": "IBAN", "parent_id": "parent"})
            .render("type", lambda row: row.type.name)
            .render("parent_id", lambda row: row.parent_name or "-")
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
    TABLES = (accounts_table,)

    def compose(self) -> ComposeResult:
        self.table = TableEditor(accounts_table(self.make_session))
        yield self.table

    def on_table_editor_row_chosen(self, event: TableEditor.RowChosen) -> None:
        event.stop()
        self.kohle.shell.open_statement(event.row.id)

    def reload(self) -> None:
        rows = self.kohle.read(lambda: ListAccount(self.make_session()).execute())
        self.table.show(rows or [])

    def focus_table(self) -> None:
        self.table.focus_table()
