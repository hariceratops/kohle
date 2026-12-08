from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar

from rich.console import RenderableType
from rich.text import Text
from sqlalchemy.orm import Session
from textual.app import ComposeResult
from textual.binding import Binding, BindingType

from kohle.app.texts import group_time, reverted_text, undo_status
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
from kohle.use_cases.operations import ListOperations, Undo


@dataclass(frozen=True, slots=True)
class HistoryLine:
    key: str
    group: int
    time: str
    label: str
    undo: str
    # Only what is known without trying: a group that is not undoable or is
    # already undone. A group a later one blocks looks live until tried.
    dimmed: bool


def _dim(line: HistoryLine, text: str) -> RenderableType:
    return Text(text, style="dim") if line.dimmed else text


def history_table(
    make_session: Callable[[], Session],
) -> Result[TableController[HistoryLine], TableEditorBuildFailed]:
    columns = ["group", "time", "label", "undo"]
    return (
        TableControllerBuilder.for_model(HistoryLine, key="key")
        .edit_policy(
            EditPolicyBuilder.for_model(HistoryLine)
            .visible(columns)
            .render("group", lambda line: _dim(line, str(line.group)))
            .render("time", lambda line: _dim(line, line.time))
            .render("label", lambda line: _dim(line, line.label or "-"))
            .render("undo", lambda line: _dim(line, line.undo or "-"))
            .readonly(columns)
            .build()
        )
        .build(make_session)
    )


class HistoryView(View):
    TABLES = (history_table,)

    # Shadows the shell's `u`: here undo acts on what the cursor shows.
    BINDINGS: ClassVar[list[BindingType]] = [Binding("u", "undo_selected", "Undo group")]

    def compose(self) -> ComposeResult:
        self.table = TableEditor(history_table(self.make_session))
        yield self.table

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return not (action == "undo_selected" and self.table.busy)

    def reload(self) -> None:
        groups = self.kohle.read(lambda: ListOperations(self.make_session()).execute())
        self.table.show(
            [
                HistoryLine(
                    key=str(group.group_id),
                    group=group.group_id,
                    time=group_time(group),
                    label=group.label or "",
                    undo=undo_status(group),
                    dimmed=not group.undoable or group.undone_by is not None,
                )
                for group in groups or []
            ]
        )

    def focus_table(self) -> None:
        self.table.focus_table()

    def action_undo_selected(self) -> None:
        line = self.table.chosen_row()
        if line is None:
            return
        self.kohle.write(lambda: Undo(self.make_session()).execute(line.group), reverted_text)
