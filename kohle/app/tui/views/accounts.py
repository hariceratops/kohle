from collections.abc import Callable

from sqlalchemy.orm import Session
from textual.app import ComposeResult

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
from kohle.use_cases.accounts import AccountRow, ListAccount


def accounts_table(
    make_session: Callable[[], Session],
) -> Result[TableController[AccountRow], TableEditorBuildFailed]:
    columns = ["name", "type", "iban"]
    return (
        TableControllerBuilder.for_model(AccountRow, key="id")
        .tree(parent="parent_id")
        .edit_policy(
            EditPolicyBuilder.for_model(AccountRow)
            .visible(columns)
            .headers({"name": "account", "iban": "IBAN"})
            .render("type", lambda row: row.type.name)
            .readonly(columns)
            .build()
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
