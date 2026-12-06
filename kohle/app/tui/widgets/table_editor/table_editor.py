from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from rich.console import RenderableType
from rich.text import Text
from statemachine import State, StateMachine
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Container
from textual.message import Message
from textual.widgets import DataTable, Input, Static

from kohle.app.tui.colours import ERROR
from kohle.app.tui.widgets.table_editor.table_controller import TableController
from kohle.app.tui.widgets.table_editor.table_editor_build_errors import (
    TableEditorBuildFailed,
)
from kohle.core.result import Result

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


@dataclass(slots=True)
class CellGeometry:
    x: float
    y: float
    width: int
    height: int


@dataclass(slots=True)
class CellContext:
    geometry: CellGeometry
    value: str


class TableCellEditor(Input):
    class CellEdited(Message):
        def __init__(self, value: str) -> None:
            super().__init__()
            self.value = value

    class CellEditCancelled(Message):
        pass

    def show(self, context: CellContext) -> None:
        g = context.geometry
        self.styles.offset = (int(g.x), int(g.y))
        self.styles.width = g.width
        self.styles.height = g.height
        self.styles.display = "block"
        self.styles.layer = "above"
        self.styles.border = "none"
        self.value = context.value
        self.focus()

    def hide(self) -> None:
        self.styles.display = "none"

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.post_message(self.CellEdited(event.value))

    def on_key(self, event) -> None:
        if event.key == "escape":
            self.post_message(self.CellEditCancelled())


class TableEditorStateMachine(StateMachine):
    navigation = State(initial=True)
    filtering = State()
    editing = State()

    edit = navigation.to(editing)
    filter = navigation.to(filtering)
    filtered = filtering.to(navigation)
    committed = editing.to(navigation)
    cancel = editing.to(navigation) | filtering.to(navigation)

    def __init__(self, owner: TableEditor[Any]) -> None:
        super().__init__()
        self.owner = owner

    def before_cancel(self) -> None:
        if self.filtering.is_active:
            self.owner.clear_filter()

    def on_enter_filtering(self) -> None:
        self.owner.show_filter()

    def on_exit_filtering(self) -> None:
        self.owner.hide_filter()


class _Grid(DataTable, inherit_bindings=False):
    """The cell grid with none of `DataTable`'s own keys: `TableEditor` owns
    every table key, so `left` and `right` reach the shell on a flat table."""

    BINDINGS: ClassVar[list[BindingType]] = []


@dataclass(frozen=True, slots=True)
class _Line:
    key: str
    depth: int
    has_children: bool
    collapsed: bool


def _as_text(cell: RenderableType) -> RenderableType:
    # A string cell is data, not markup: an account named "[x]" must show as typed.
    return Text(cell) if isinstance(cell, str) else cell


def _plain(cell: RenderableType) -> str:
    return cell.plain if isinstance(cell, Text) else str(cell)


class TableEditor[R: "DataclassInstance"](Container):
    DEFAULT_CSS = """
    TableEditor { height: 1fr; }
    TableEditor > _Grid { height: 1fr; }
    TableEditor > #filter { height: 1; border: none; padding: 0; display: none; }
    TableEditor > #build-error { height: auto; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("j,down", "cursor_down", "Down", show=False),
        Binding("k,up", "cursor_up", "Up", show=False),
        Binding("g", "pending_top", "Top", show=False),
        Binding("home", "cursor_top", "Top", show=False),
        Binding("G,end", "cursor_bottom", "Bottom", show=False),
        Binding("h,left", "collapse", "Collapse", show=False),
        Binding("l,right", "expand", "Expand", show=False),
        Binding("w", "column_next", "Next column", show=False),
        Binding("b", "column_previous", "Previous column", show=False),
        Binding("slash", "filter", "Filter"),
        Binding("enter", "choose", "Choose", show=False),
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    _MOVES = frozenset({"cursor_down", "cursor_up", "pending_top", "cursor_top", "cursor_bottom", "filter", "choose"})

    class RowChosen(Message):
        def __init__(self, row: Any) -> None:
            super().__init__()
            self.row = row

    def __init__(self, built: Result[TableController[R], TableEditorBuildFailed]) -> None:
        super().__init__()
        self.controller: TableController[R] | None = None
        self.build_error: TableEditorBuildFailed | None = None
        if built.is_err:
            self.build_error = built.unwrap_err()
        else:
            self.controller = built.unwrap()
        self.machine = TableEditorStateMachine(self)
        self.rows: list[R] = []
        self.collapsed: set[str] = set()
        self.filter_text = ""
        self._pending_top = False
        self.grid = _Grid(cursor_type=self._cursor_type())
        self.filter_input = Input(placeholder="filter", id="filter")

    def _cursor_type(self) -> Any:
        # Several editable columns need a cell to say which one `e` edits.
        if self.controller is not None and len(self.controller.editable_columns) > 1:
            return "cell"
        return "row"

    def compose(self) -> ComposeResult:
        if self.controller is None:
            yield Static(Text(str(self.build_error), style=ERROR), id="build-error")
            return
        for policy in self.controller.populate_columns():
            self.grid.add_column(policy.header, key=policy.column)
        yield self.grid
        yield self.filter_input

    @property
    def busy(self) -> bool:
        return not self.machine.navigation.is_active

    def focus_table(self) -> None:
        if self.controller is not None:
            self.grid.focus()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if self.controller is None:
            return False
        navigating = self.machine.navigation.is_active
        if action == "cancel":
            return not navigating
        if action in ("collapse", "expand"):
            return navigating and self.controller.is_tree
        if action in ("column_next", "column_previous"):
            return navigating and self.grid.cursor_type == "cell"
        if action in self._MOVES:
            return navigating
        return True

    # Rows

    def show(self, rows: Sequence[R]) -> None:
        self.rows = list(rows)
        self._refresh()

    def _lines(self) -> list[_Line]:
        controller = self.controller
        assert controller is not None
        keys = [controller.key_of(r) for r in self.rows]
        parents = {k: controller.parent_of(r) for k, r in zip(keys, self.rows, strict=True)}
        known = set(keys)
        children: dict[str | None, list[str]] = {}
        for key in keys:
            parent = parents[key]
            children.setdefault(parent if parent in known else None, []).append(key)

        keep: set[str] | None = None
        if self.filter_text:
            needle = self.filter_text.lower()
            keep = set()
            for key, (_, cells) in zip(keys, controller.populate_rows(self.rows), strict=True):
                if any(needle in _plain(cell).lower() for cell in cells):
                    keep.add(key)
                    # An ancestor stays so the match shows where it sits.
                    ancestor = parents[key]
                    while ancestor in known and ancestor not in keep:
                        keep.add(ancestor)
                        ancestor = parents[ancestor]

        lines: list[_Line] = []

        def walk(key: str, depth: int) -> None:
            kids = children.get(key, [])
            collapsed = key in self.collapsed and keep is None
            lines.append(_Line(key, depth, bool(kids), collapsed))
            if not collapsed:
                for kid in kids:
                    if keep is None or kid in keep:
                        walk(kid, depth + 1)

        for root in children.get(None, []):
            if keep is None or root in keep:
                walk(root, 0)
        return lines

    def _cursor_key(self) -> str | None:
        if self.grid.row_count == 0:
            return None
        return self.grid.coordinate_to_cell_key(self.grid.cursor_coordinate).row_key.value

    def _refresh(self) -> None:
        controller = self.controller
        if controller is None:
            return
        previous_key = self._cursor_key()
        previous_row = self.grid.cursor_row
        self.grid.clear()
        by_key = {k: cells for k, cells in controller.populate_rows(self.rows)}
        lines = self._lines()
        for line in lines:
            cells = [_as_text(c) for c in by_key[line.key]]
            if controller.is_tree:
                marker = ("▸ " if line.collapsed else "▾ ") if line.has_children else "  "
                first = cells[0]
                prefix = "  " * line.depth + marker
                cells[0] = Text(prefix) + first if isinstance(first, Text) else first
            self.grid.add_row(*cells, key=line.key)
        if lines:
            keys = [line.key for line in lines]
            target = keys.index(previous_key) if previous_key in keys else min(previous_row, len(keys) - 1)
            self.grid.move_cursor(row=target)

    def chosen_row(self) -> R | None:
        key = self._cursor_key()
        if key is None or self.controller is None:
            return None
        return next((r for r in self.rows if self.controller.key_of(r) == key), None)

    # Keys

    def on_key(self, event: Any) -> None:
        if event.key != "g":
            self._pending_top = False

    def action_cursor_down(self) -> None:
        self.grid.move_cursor(row=min(self.grid.cursor_row + 1, self.grid.row_count - 1))

    def action_cursor_up(self) -> None:
        self.grid.move_cursor(row=max(self.grid.cursor_row - 1, 0))

    def action_pending_top(self) -> None:
        if self._pending_top:
            self._pending_top = False
            self.action_cursor_top()
        else:
            self._pending_top = True

    def action_cursor_top(self) -> None:
        self.grid.move_cursor(row=0)

    def action_cursor_bottom(self) -> None:
        self.grid.move_cursor(row=max(self.grid.row_count - 1, 0))

    def action_column_next(self) -> None:
        self.grid.move_cursor(column=min(self.grid.cursor_column + 1, len(self.grid.columns) - 1))

    def action_column_previous(self) -> None:
        self.grid.move_cursor(column=max(self.grid.cursor_column - 1, 0))

    def action_collapse(self) -> None:
        key = self._cursor_key()
        if key is None:
            return
        lines = self._lines()
        line = next(ln for ln in lines if ln.key == key)
        if line.has_children and not line.collapsed:
            self.collapsed.add(key)
            self._refresh()
            return
        assert self.controller is not None
        row = self.chosen_row()
        parent = None if row is None else self.controller.parent_of(row)
        keys = [ln.key for ln in lines]
        if parent is not None and parent in keys:
            self.grid.move_cursor(row=keys.index(parent))

    def action_expand(self) -> None:
        key = self._cursor_key()
        if key is not None and key in self.collapsed:
            self.collapsed.discard(key)
            self._refresh()

    def action_choose(self) -> None:
        row = self.chosen_row()
        if row is not None:
            self.post_message(self.RowChosen(row))

    def action_filter(self) -> None:
        self.machine.send("filter")

    def action_cancel(self) -> None:
        self.machine.send("cancel")

    # Filter

    def show_filter(self) -> None:
        self.filter_input.display = True
        self.filter_input.focus()

    def hide_filter(self) -> None:
        self.filter_input.display = False
        self.grid.focus()

    def clear_filter(self) -> None:
        self.filter_text = ""
        self.filter_input.value = ""
        self._refresh()

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if event.value != self.filter_text:
            self.filter_text = event.value
            self._refresh()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.machine.send("filtered")
