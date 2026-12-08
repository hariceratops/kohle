from collections.abc import Callable
from dataclasses import dataclass, fields, is_dataclass
from typing import TYPE_CHECKING

from rich.console import RenderableType

from kohle.app.tui.widgets.table_editor.table_editor_build_errors import (
    NotAFrozenRowDataclass,
    NoVisibleColumns,
    TableEditorBuildError,
    TableEditorBuildFailed,
    UnknownColumnsRequested,
)
from kohle.core.result import Result

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


def is_frozen_row_dataclass(row_type: type) -> bool:
    # A mapped class is rejected even when it is also a dataclass: rows are
    # values read from a closed session, never ORM instances.
    return (
        is_dataclass(row_type)
        and row_type.__dataclass_params__.frozen  # type: ignore[attr-defined]
        and not hasattr(row_type, "__table__")
    )


def row_columns(row_type: type) -> list[str]:
    return [f.name for f in fields(row_type)]


def default_render(column: str) -> Callable[[object], RenderableType]:
    def render(row: object) -> RenderableType:
        value = getattr(row, column)
        return "-" if value is None else str(value)

    return render


@dataclass(frozen=True, slots=True)
class EditPolicy[R]:
    column: str
    header: str
    readonly: bool
    render: Callable[[R], RenderableType]


class EditPolicyBuilder[R: "DataclassInstance"]:
    def __init__(self, row_type: type[R]) -> None:
        self.row_type = row_type
        self._visible: list[str] = []
        self._headers: dict[str, str] = {}
        self._renders: dict[str, Callable[[R], RenderableType]] = {}
        self._readonly: list[str] = []

    @classmethod
    def for_model(cls, row_type: type[R]) -> "EditPolicyBuilder[R]":
        return cls(row_type)

    def visible(self, columns: list[str]) -> "EditPolicyBuilder[R]":
        self._visible = list(columns)
        return self

    def headers(self, headers: dict[str, str]) -> "EditPolicyBuilder[R]":
        self._headers = dict(headers)
        return self

    def render(self, column: str, render: Callable[[R], RenderableType]) -> "EditPolicyBuilder[R]":
        self._renders[column] = render
        return self

    def readonly(self, columns: list[str]) -> "EditPolicyBuilder[R]":
        self._readonly = list(columns)
        return self

    def build(self) -> Result[list[EditPolicy[R]], TableEditorBuildFailed]:
        what = f"{self.row_type.__name__} table"
        if not is_frozen_row_dataclass(self.row_type):
            return Result.err(TableEditorBuildFailed(what, [NotAFrozenRowDataclass(self.row_type)]))
        known = set(row_columns(self.row_type))
        errors: list[TableEditorBuildError] = []
        if not self._visible:
            errors.append(NoVisibleColumns())
        for operation, named in (
            ("setting visibility", self._visible),
            ("setting headers", list(self._headers)),
            ("setting rendering", list(self._renders)),
            ("setting readonly attribute", self._readonly),
        ):
            unknown = [c for c in named if c not in known]
            if unknown:
                errors.append(UnknownColumnsRequested(unknown, operation))
        if errors:
            return Result.err(TableEditorBuildFailed(what, errors))
        return Result.ok([
            EditPolicy(
                column,
                self._headers.get(column, column),
                column in self._readonly,
                self._renders.get(column, default_render(column)),
            )
            for column in self._visible
        ])
