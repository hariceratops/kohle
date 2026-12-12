from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from rich.console import RenderableType
from sqlalchemy.orm import Session

from kohle.app.tui.widgets.table_editor.column_editor import ColumnEditor
from kohle.app.tui.widgets.table_editor.table_edit_policy import (
    EditPolicy,
    is_frozen_row_dataclass,
    row_columns,
)
from kohle.app.tui.widgets.table_editor.table_editor_build_errors import (
    EditorOnReadonlyColumn,
    MissingColumnEditor,
    MissingEditPolicy,
    MultipleColumnEditor,
    MultipleEditPolicy,
    NotAFrozenRowDataclass,
    TableEditorBuildError,
    TableEditorBuildFailed,
    UnknownColumnsRequested,
)
from kohle.core.result import Result
from kohle.use_cases.edits import Edited

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


class TableController[R: "DataclassInstance"]:
    """One table: its columns, how its rows render and which edit each
    editable column runs. Immutable after build; it never reads and never
    opens the `Result` an edit returns."""

    def __init__(
        self,
        row_type: type[R],
        key: str,
        parent: str | None,
        policies: tuple[EditPolicy[R], ...],
        editors: dict[str, ColumnEditor[R, Any]],
        make_session: Callable[[], Session],
    ) -> None:
        self.row_type = row_type
        self.key = key
        self.parent = parent
        self.policies = policies
        self.editors = editors
        self.make_session = make_session

    @property
    def is_tree(self) -> bool:
        return self.parent is not None

    @property
    def editable_columns(self) -> list[str]:
        return [p.column for p in self.policies if not p.readonly]

    def populate_columns(self) -> tuple[EditPolicy[R], ...]:
        return self.policies

    def populate_rows(self, rows: Sequence[R]) -> list[tuple[str, list[RenderableType]]]:
        return [(self.key_of(row), [p.render(row) for p in self.policies]) for row in rows]

    def key_of(self, row: R) -> str:
        return str(getattr(row, self.key))

    def parent_of(self, row: R) -> str | None:
        if self.parent is None:
            return None
        parent = getattr(row, self.parent)
        return None if parent is None else str(parent)

    def editor(self, column: str) -> ColumnEditor[R, Any] | None:
        return self.editors.get(column)

    def request_edit[V](self, row: R, column: str, value: V | None) -> Result[Edited[V], Any]:
        return self.editors[column].invoke(self.make_session(), row, value)


class TableControllerBuilder[R: "DataclassInstance"]:
    def __init__(self, row_type: type[R], key: str) -> None:
        self.row_type = row_type
        self.key = key
        self._parent: str | None = None
        self._policies: list[EditPolicy[R]] = []
        self._policy_calls = 0
        self._editors: list[tuple[str, ColumnEditor[R, Any]]] = []
        self._errors: list[TableEditorBuildError] = []

    @classmethod
    def for_model(cls, row_type: type[R], key: str) -> "TableControllerBuilder[R]":
        return cls(row_type, key)

    def tree(self, parent: str) -> "TableControllerBuilder[R]":
        self._parent = parent
        return self

    def absorb[V](self, result: Result[V, TableEditorBuildFailed]) -> V | None:
        """Keep a sub-builder's value, or take all of its errors."""
        if result.is_err:
            self._errors.extend(result.unwrap_err().errors)
            return None
        return result.unwrap()

    def edit_policy(self, policies: Result[list[EditPolicy[R]], TableEditorBuildFailed]) -> "TableControllerBuilder[R]":
        self._policy_calls += 1
        built = self.absorb(policies)
        if built is not None and self._policy_calls == 1:
            self._policies = built
        return self

    def editor(
        self, column: str, editor: Result[ColumnEditor[R, Any], TableEditorBuildFailed]
    ) -> "TableControllerBuilder[R]":
        built = self.absorb(editor)
        if built is not None:
            self._editors.append((column, built))
        return self

    def build(self, make_session: Callable[[], Session]) -> Result[TableController[R], TableEditorBuildFailed]:
        what = f"{self.row_type.__name__} table"
        if not is_frozen_row_dataclass(self.row_type):
            return Result.err(TableEditorBuildFailed(what, [*self._errors, NotAFrozenRowDataclass(self.row_type)]))
        errors = list(self._errors)
        known = set(row_columns(self.row_type))
        for operation, named in (
            ("setting the row key", [self.key]),
            ("setting the tree parent", [] if self._parent is None else [self._parent]),
            ("binding editors", [column for column, _ in self._editors]),
        ):
            unknown = [c for c in named if c not in known]
            if unknown:
                errors.append(UnknownColumnsRequested(unknown, operation))
        if self._policy_calls == 0:
            errors.append(MissingEditPolicy())
        if self._policy_calls > 1:
            errors.append(MultipleEditPolicy())
        policies = tuple(self._policies)
        by_column: dict[str, ColumnEditor[R, Any]] = {}
        for column, editor in self._editors:
            if column in by_column:
                errors.append(MultipleColumnEditor(column))
            by_column[column] = editor
        if policies:
            editable = [p.column for p in policies if not p.readonly]
            errors += [MissingColumnEditor(c) for c in editable if c not in by_column]
            shown = {p.column for p in policies}
            # A hidden column is reached by a key instead of a cell, which only a picker supports.
            errors += [
                EditorOnReadonlyColumn(c)
                for c, e in by_column.items()
                if c not in editable and (c in shown or e.choices is None)
            ]
        if errors:
            return Result.err(TableEditorBuildFailed(what, errors))
        return Result.ok(TableController(self.row_type, self.key, self._parent, policies, by_column, make_session))
