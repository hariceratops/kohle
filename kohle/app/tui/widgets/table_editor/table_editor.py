from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, cast

from rich.console import RenderableType
from rich.text import Text
from statemachine import State, StateMachine
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Container
from textual.message import Message
from textual.widgets import DataTable, Input, Static

from kohle.app.tui.colours import ERROR
from kohle.app.tui.widgets.table_editor.fuzzy_picker import FuzzyPicker
from kohle.app.tui.widgets.table_editor.table_controller import TableController
from kohle.app.tui.widgets.table_editor.table_edit_policy import EditPolicy
from kohle.app.tui.widgets.table_editor.table_editor_build_errors import (
    TableEditorBuildFailed,
)
from kohle.core.result import Result

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

    from kohle.app.tui.tui import KohleApp

# Wide enough that an IBAN typed into a narrow column stays readable.
MIN_EDITOR_WIDTH = 24


@dataclass(slots=True)
class CellGeometry:
    x: float
    y: float
    width: int
    height: int


@dataclass(slots=True)
class CellContext:
    geometry: CellGeometry | None
    value: str
    row: Any
    column: str
    header: str


class TableCellEditor(Input):
    DEFAULT_CSS = """
    TableCellEditor { position: absolute; layer: above; display: none; height: 1; border: none; padding: 0 1; }
    """

    class CellEdited(Message):
        def __init__(self, value: str | None) -> None:
            super().__init__()
            self.value = value

    def __init__(self) -> None:
        super().__init__(id="cell-editor")
        self.clearable = False

    def show(self, context: CellContext, clearable: bool) -> None:
        self.clearable = clearable
        assert context.geometry is not None
        self.place(context.geometry)
        self.styles.display = "block"
        self.value = context.value
        self.focus()

    def place(self, geometry: CellGeometry) -> None:
        self.styles.offset = (int(geometry.x), int(geometry.y))
        self.styles.width = max(geometry.width, MIN_EDITOR_WIDTH)

    def hide(self) -> None:
        self.styles.display = "none"

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.post_message(self.CellEdited(event.value))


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

    def on_enter_editing(self) -> None:
        self.owner.show_editor()

    def on_exit_editing(self) -> None:
        self.owner.hide_editor()

    def on_enter_filtering(self) -> None:
        self.owner.show_filter()

    def on_exit_filtering(self) -> None:
        self.owner.hide_filter()


class _Grid(DataTable, inherit_bindings=False):
    """The cell grid with none of `DataTable`'s own keys: `TableEditor` owns
    every table key, so `h`, `l`, `left` and `right` reach the view."""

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
    TableEditor { height: 1fr; layers: base above; }
    TableEditor > _Grid { height: 1fr; }
    TableEditor > #filter { height: 1; border: none; padding: 0; display: none; }
    TableEditor > #build-error { height: auto; }
    TableEditor > _Grid > .datatable--cursor { background: transparent; color: $foreground; text-style: reverse dim; }
    TableEditor > _Grid:focus > .datatable--cursor { background: transparent; color: $foreground; text-style: reverse; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("j,down", "cursor_down", "Down", show=False),
        Binding("k,up", "cursor_up", "Up", show=False),
        Binding("g", "pending_top", "Top", show=False, key_display="gg"),
        Binding("home", "cursor_top", "Top", show=False),
        Binding("G,end", "cursor_bottom", "Bottom", show=False),
        Binding("w", "column_next", "Next column", show=False),
        Binding("b", "column_previous", "Previous column", show=False),
        Binding("e", "edit", "Edit"),
        # `ctrl+x` is `Input`'s own cut key, and a binding on the editor itself
        # would replace it everywhere. Here a priority binding wins over the
        # focused editor's, and `check_action` gives the key back to it unless
        # the open editor's column is clearable.
        Binding("ctrl+x", "clear_cell", "Clear", priority=True),
        Binding("slash", "filter", "Filter"),
        Binding("enter", "toggle_collapse", "Collapse or expand", show=False),
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    _MOVES = frozenset({"cursor_down", "cursor_up", "pending_top", "cursor_top", "cursor_bottom", "filter", "toggle_collapse"})

    class Highlighted(Message):
        """The row under the cursor changed, including to no row."""

        def __init__(self, editor: TableEditor[Any], key: str | None) -> None:
            super().__init__()
            self.editor = editor
            self.key = key

        @property
        def control(self) -> TableEditor[Any]:
            return self.editor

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
        self._highlighted: str | None = None
        self.grid = _Grid(cursor_type=self._cursor_type())
        self.filter_input = Input(placeholder="filter", id="filter")
        self.cell_editor = TableCellEditor()
        self.context: CellContext | None = None
        # Rows a view adds for structure only, such as a group heading.
        self.fixed: Callable[[Any], bool] = lambda row: False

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
        yield self.cell_editor

    def on_mount(self) -> None:
        # The editor stays anchored to its cell when the table scrolls.
        self.watch(self.grid, "scroll_x", self._anchor, init=False)
        self.watch(self.grid, "scroll_y", self._anchor, init=False)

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
        if action == "clear_cell":
            return self.machine.editing.is_active and self.cell_editor.clearable and self.cell_editor.display
        if action == "edit":
            return bool(self.controller.editable_columns)
        if action == "toggle_collapse":
            return navigating and self.controller.is_tree
        if action in ("column_next", "column_previous"):
            return navigating and self.grid.cursor_type == "cell"
        if action in self._MOVES:
            return navigating
        return True

    @property
    def kohle(self) -> KohleApp:
        return cast("KohleApp", self.app)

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
        previous_column = self.grid.cursor_column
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
            self.grid.move_cursor(row=target, column=previous_column)
        self._note_cursor()

    def _note_cursor(self) -> None:
        # Compared by row key: the grid posts nothing when the coordinate is
        # unchanged but another row sits there, or when no row is left.
        key = self._cursor_key()
        if key != self._highlighted:
            self._highlighted = key
            self.post_message(self.Highlighted(self, key))

    def on_data_table_cell_highlighted(self) -> None:
        self._note_cursor()

    def on_data_table_row_highlighted(self) -> None:
        self._note_cursor()

    def chosen_row(self) -> R | None:
        key = self._cursor_key()
        if key is None or self.controller is None:
            return None
        return next((r for r in self.rows if self.controller.key_of(r) == key), None)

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

    def action_toggle_collapse(self) -> None:
        key = self._cursor_key()
        line = next((ln for ln in self._lines() if ln.key == key), None)
        if line is None or not line.has_children:
            return
        self.collapsed.symmetric_difference_update({line.key})
        self._refresh()

    def action_edit(self) -> None:
        controller = self.controller
        row = self.chosen_row()
        if controller is None or row is None:
            return
        if self.fixed(row):
            self.kohle.say("This row cannot be edited", error=True)
            return
        reader = self.kohle.reader
        if reader is not None:
            self.kohle.say(str(reader), error=True)
            return
        if self.grid.cursor_type == "cell":
            policy = controller.policies[self.grid.cursor_column]
        else:
            policy = next(p for p in controller.policies if not p.readonly)
        if policy.readonly:
            self.kohle.say(f"{policy.header} cannot be edited", error=True)
            return
        self.edit_column(policy.column, policy.header)

    def edit_column(self, column: str, header: str) -> None:
        """Open `column`'s editor on the row under the cursor, whether or not
        the column is shown. A column that is not shown has a picker editor."""
        row = self.chosen_row()
        if self.controller is None or row is None:
            return
        if self.fixed(row):
            self.kohle.say("This row cannot be edited", error=True)
            return
        reader = self.kohle.reader
        if reader is not None:
            self.kohle.say(str(reader), error=True)
            return
        shown = any(p.column == column for p in self.grid_policies())
        value = getattr(row, column)
        self.context = CellContext(
            self._geometry(column) if shown else None, "" if value is None else str(value), row, column, header
        )
        self.machine.send("edit")

    def action_filter(self) -> None:
        self.machine.send("filter")

    def action_cancel(self) -> None:
        self.machine.send("cancel")

    def _geometry(self, column: str) -> CellGeometry:
        index = [p.column for p in self.grid_policies()].index(column)
        columns = list(self.grid.ordered_columns)
        left = sum(c.get_render_width(self.grid) for c in columns[:index])
        width = columns[index].get_render_width(self.grid)
        top = self.grid.header_height if self.grid.show_header else 0
        grid = self.grid.region.offset - self.region.offset
        x = grid.x + left - int(self.grid.scroll_x)
        y = grid.y + top + self.grid.cursor_row - int(self.grid.scroll_y)
        return CellGeometry(x, y, width, 1)

    def grid_policies(self) -> tuple[EditPolicy[R], ...]:
        return () if self.controller is None else self.controller.policies

    def _anchor(self, _: float) -> None:
        if self.context is not None and self.context.geometry is not None and self.cell_editor.display:
            self.context.geometry = self._geometry(self.context.column)
            self.cell_editor.place(self.context.geometry)

    def on_resize(self) -> None:
        self._anchor(0)

    def show_editor(self) -> None:
        context, controller = self.context, self.controller
        if context is None or controller is None:
            return
        editor = controller.editors[context.column]
        if editor.choices is None:
            self.cell_editor.show(context, editor.clearable)
            return
        choices = editor.choices(self.rows, context.row)
        picker = FuzzyPicker(
            f"Choose {context.header}",
            choices,
            getattr(context.row, context.column),
            lambda value, label: self._submit(value, label),
        )
        self.app.push_screen(picker, self._picker_closed)

    def hide_editor(self) -> None:
        self.context = None
        self.cell_editor.hide()
        self.grid.focus()

    def _picker_closed(self, committed: bool | None) -> None:
        self.machine.send("committed" if committed else "cancel")
        self.grid.focus()

    def _submit(self, value: Any, label: str) -> Exception | None:
        """One edit through `KohleApp.write`. A refusal returns its error and
        leaves the editor open with what was typed."""
        context, controller = self.context, self.controller
        if context is None or controller is None:
            return None
        editor = controller.editors[context.column]
        return self.kohle.write(
            lambda: controller.request_edit(context.row, context.column, value),
            lambda edited: editor.said(context.row, edited, label),
        )

    def on_table_cell_editor_cell_edited(self, event: TableCellEditor.CellEdited) -> None:
        event.stop()
        self._commit(event.value)

    def action_clear_cell(self) -> None:
        self._commit(None)

    def _commit(self, value: str | None) -> None:
        if self._submit(value, value or "") is None:
            self.machine.send("committed")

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
        if event.input is not self.filter_input:
            return
        event.stop()
        if event.value != self.filter_text:
            self.filter_text = event.value
            self._refresh()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input is not self.filter_input:
            return
        event.stop()
        self.machine.send("filtered")
