import inspect
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy.orm import Session

from kohle.app.tui.widgets.table_editor.table_edit_policy import (
    is_frozen_row_dataclass,
    row_columns,
)
from kohle.app.tui.widgets.table_editor.table_editor_build_errors import (
    NotAFrozenRowDataclass,
    NotAnEditUseCase,
    TableEditorBuildError,
    TableEditorBuildFailed,
    UnknownColumnsRequested,
)
from kohle.core.result import Result
from kohle.use_cases.edits import Edited

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


class EditsById[V, E: Exception](Protocol):
    """An edit use case: `execute(id, value)`, built from a session."""

    def __init__(self, session: Session, /) -> None: ...

    def execute(self, entity_id: int, value: V, /) -> Result[Edited[V], E]: ...


@dataclass(frozen=True, slots=True)
class ColumnEditor[R, V]:
    use_case: type[EditsById[V, Any]]
    key: str
    said: Callable[[R, Edited[V], str], str]
    clearable: bool
    choices: Callable[[Sequence[R], R], list[tuple[str, V | None]]] | None

    def invoke(self, session: Session, row: R, value: V | None) -> Result[Edited[V], Any]:
        return self.use_case(session).execute(getattr(row, self.key), value)  # type: ignore[arg-type]


class ColumnEditorBuilder[R: "DataclassInstance", V]:
    def __init__(
        self,
        use_case: type[EditsById[V, Any]],
        row_type: type[R],
        key: str,
        said: Callable[[R, Edited[V], str], str],
    ) -> None:
        self.use_case = use_case
        self.row_type = row_type
        self.key = key
        self.said = said
        self._clearable = False
        self._choices: Callable[[Sequence[R], R], list[tuple[str, V | None]]] | None = None

    @classmethod
    def for_use_case(
        cls,
        use_case: type[EditsById[V, Any]],
        row_type: type[R],
        key: str,
        said: Callable[[R, Edited[V], str], str],
    ) -> "ColumnEditorBuilder[R, V]":
        return cls(use_case, row_type, key, said)

    def clearable(self) -> "ColumnEditorBuilder[R, V]":
        self._clearable = True
        return self

    def choices(
        self, choices: Callable[[Sequence[R], R], list[tuple[str, V | None]]]
    ) -> "ColumnEditorBuilder[R, V]":
        self._choices = choices
        return self

    def build(self) -> Result[ColumnEditor[R, V], TableEditorBuildFailed]:
        what = f"{self.use_case.__name__} editor"
        if not is_frozen_row_dataclass(self.row_type):
            return Result.err(TableEditorBuildFailed(what, [NotAFrozenRowDataclass(self.row_type)]))
        errors: list[TableEditorBuildError] = []
        if self.key not in row_columns(self.row_type):
            errors.append(UnknownColumnsRequested([self.key], "binding the key"))
        # `self` is not a parameter of the unbound function the class holds.
        parameters = list(inspect.signature(self.use_case.execute).parameters.values())[1:]
        if len(parameters) != 2:
            errors.append(NotAnEditUseCase(self.use_case))
        if errors:
            return Result.err(TableEditorBuildFailed(what, errors))
        return Result.ok(ColumnEditor(self.use_case, self.key, self.said, self._clearable, self._choices))
