from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class TableEditorBuildError(Exception):
    pass


@dataclass
class NotAFrozenRowDataclass(TableEditorBuildError):
    row_type: type

    def __str__(self) -> str:
        return f"{self.row_type.__name__} is not a frozen dataclass"


@dataclass
class UnknownColumnsRequested(TableEditorBuildError):
    columns: list[str]
    operation: str

    def __str__(self) -> str:
        return f"Unknown columns {self.columns} requested for operation {self.operation}"


@dataclass
class NoVisibleColumns(TableEditorBuildError):
    def __str__(self) -> str:
        return "No visible columns mentioned"


@dataclass
class MissingEditPolicy(TableEditorBuildError):
    def __str__(self) -> str:
        return "No edit policy given"


@dataclass
class MultipleEditPolicy(TableEditorBuildError):
    def __str__(self) -> str:
        return "More than one edit policy given"


@dataclass
class MissingColumnEditor(TableEditorBuildError):
    column: str

    def __str__(self) -> str:
        return f"Editable column {self.column} has no editor"


@dataclass
class EditorOnReadonlyColumn(TableEditorBuildError):
    column: str

    def __str__(self) -> str:
        return f"Column {self.column} is read-only, or hidden without choices, but has an editor"


@dataclass
class MultipleColumnEditor(TableEditorBuildError):
    column: str

    def __str__(self) -> str:
        return f"Column {self.column} has more than one editor"


@dataclass
class NotAnEditUseCase(TableEditorBuildError):
    use_case: Callable

    def __str__(self) -> str:
        return f"{self.use_case.__name__}.execute does not take exactly an id and a value"


@dataclass
class TableEditorBuildFailed(TableEditorBuildError):
    what: str
    errors: list[TableEditorBuildError]

    def __str__(self) -> str:
        return f"{self.what}: " + "; ".join(str(e) for e in self.errors)
