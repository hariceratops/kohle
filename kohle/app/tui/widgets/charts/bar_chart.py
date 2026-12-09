"""One labelled horizontal bar per row, shared by the budget and spending charts.

Design `dev/design/tui-graphs.md` §3.2, §3.3."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby
from typing import Any, ClassVar

from rich.cells import cell_len
from rich.text import Text
from textual.binding import Binding, BindingType
from textual.geometry import Size
from textual.message import Message
from textual.widget import Widget

from kohle.app.tui import colours
from kohle.app.tui.widgets.charts.fit import clip, fits, too_small_text, wrapped

NAME_MAX = 24
NAME_FLOOR = 8
BAR_MIN = 10
AXIS_BAR_MIN = 20
GROUP_INDENT = 2
_EIGHTHS = " ▏▎▍▌▋▊▉█"


@dataclass(frozen=True, slots=True)
class BarRow:
    key: str
    name: str
    value: Decimal
    label: Text
    mark: Decimal | None = None
    overshoot: str | None = None
    note: str | None = None
    group: str | None = None


@dataclass(frozen=True, slots=True)
class Tick:
    at: Decimal
    label: str


@dataclass(frozen=True, slots=True)
class BarLayout:
    stage: int
    indent: int
    name_w: int
    bar_w: int
    label_w: int
    over_w: int
    note_w: int

    @property
    def axis(self) -> bool:
        return self.stage == 1


def bar_layout(rows: Sequence[BarRow], ticks: Sequence[Tick], width: int) -> BarLayout:
    """Stage 1 draws everything, 2 drops the axis line, 3 the value labels and 4
    the notes. The overshoot column is in every stage."""
    indent = GROUP_INDENT if any(r.group is not None for r in rows) else 0
    name = min(NAME_MAX, max((indent + cell_len(r.name) for r in rows), default=0))
    label = max((r.label.cell_len for r in rows), default=0)
    over = max((cell_len(r.overshoot) for r in rows if r.overshoot), default=0)
    note = max((cell_len(r.note) for r in rows if r.note), default=0)

    def bar_beside(*columns: int) -> int:
        return width - sum(c + 1 for c in columns if c)

    if ticks and bar_beside(name, label, over, note) >= AXIS_BAR_MIN:
        return BarLayout(1, indent, name, bar_beside(name, label, over, note), label, over, note)
    if bar_beside(name, label, over, note) >= BAR_MIN:
        return BarLayout(2, indent, name, bar_beside(name, label, over, note), label, over, note)
    if bar_beside(name, over, note) >= BAR_MIN:
        return BarLayout(3, indent, name, bar_beside(name, over, note), 0, over, note)
    room = width - BAR_MIN - 1 - (over + 1 if over else 0)
    name_w = min(name, max(NAME_FLOOR, min(max(NAME_FLOOR, width // 3), room)))
    return BarLayout(4, indent, name_w, max(0, bar_beside(name_w, over)), 0, over, 0)


def _items(rows: Sequence[BarRow], grouped: bool) -> list[int | str]:
    """Row indices in order, each group's first row preceded by its heading."""
    items: list[int | str] = []
    previous: str | None = None
    for i, row in enumerate(rows):
        if grouped and row.group is not None and row.group != previous:
            items.append(row.group)
        previous = row.group
        items.append(i)
    return items


def _scrolled(items: Sequence[int | str], cursor: int, offset: int, height: int) -> int:
    if height <= 0 or not items:
        return 0
    line = items.index(cursor)
    first = line - 1 if line > 0 and isinstance(items[line - 1], str) else line
    offset = min(offset, first)
    if line >= offset + height:
        offset = line - height + 1
    return max(0, min(offset, len(items) - height))


def _bar(row: BarRow, top: Decimal, width: int) -> Text:
    if top <= 0 or width <= 0:
        return Text(" " * max(width, 0))
    clipped = row.value > top
    full = width * 8 if clipped else min(int(row.value * width * 8 / top), width * 8)
    mark_col = None if row.mark is None else min(width - 1, max(0, int(row.mark * width / top)))
    past = row.mark is not None and row.value > row.mark
    cells: list[tuple[str, str]] = []
    for c in range(width):
        amount = max(0, min(8, full - c * 8))
        if clipped and c == width - 1:
            cells.append(("»", colours.ERROR if past else ""))
        elif c == mark_col:
            cells.append(("│", ""))
        else:
            red = mark_col is not None and c > mark_col and amount > 0
            cells.append((_EIGHTHS[amount], colours.ERROR if red else ""))
    out = Text()
    for style, run in groupby(cells, key=lambda cell: cell[1]):
        out.append("".join(glyph for glyph, _ in run), style)
    return out


def _axis(ticks: Sequence[Tick], top: Decimal, layout: BarLayout) -> Text:
    cells = [" "] * layout.bar_w
    end = -2
    for tick in ticks:
        n = cell_len(tick.label)
        col = int(tick.at * layout.bar_w / top) if top > 0 else 0
        start = max(0, min(col, layout.bar_w - n))
        if start <= end + 1 or n > layout.bar_w:
            continue
        cells[start : start + n] = tick.label
        end = start + n - 1
    axis = Text(" " * (layout.name_w + 1) + "".join(cells))
    axis.rstrip()
    return axis


def _pad_left(text: Text, width: int) -> Text:
    return Text(" " * (width - text.cell_len)) + text


def render_bars(
    rows: Sequence[BarRow],
    top: Decimal,
    ticks: Sequence[Tick],
    size: Size,
    cursor: int,
    offset: int,
) -> list[Text]:
    if size.width <= 0 or size.height <= 0 or not rows:
        return []
    layout = bar_layout(rows, ticks, size.width)
    items = _items(rows, True)
    lines: list[Text] = []
    if layout.axis:
        lines.append(clip(_axis(ticks, top, layout), size.width))
    for item in items[offset : offset + size.height - len(lines)]:
        if isinstance(item, str):
            lines.append(clip(Text(item), size.width))
            continue
        row = rows[item]
        parts = [_name_cell(row, layout, item == cursor), _bar(row, top, layout.bar_w)]
        if layout.label_w:
            parts.append(_pad_left(row.label, layout.label_w))
        if layout.over_w:
            parts.append(_pad_left(Text(row.overshoot or "", colours.ERROR), layout.over_w))
        if layout.note_w:
            parts.append(Text(row.note or ""))
        line = Text(" ").join(parts)
        line.rstrip()
        lines.append(clip(line, size.width))
    return lines[: size.height]


def _name_cell(row: BarRow, layout: BarLayout, selected: bool) -> Text:
    room = max(layout.name_w - layout.indent, 0)
    name = clip(Text(row.name), room).plain
    cell = Text(" " * layout.indent if row.group is not None else "")
    cell.append(name, "reverse" if selected else "")
    cell.append(" " * (layout.name_w - cell.cell_len))
    return cell


def render_plain(rows: Sequence[BarRow], size: Size, cursor: int, offset: int) -> list[Text]:
    lines: list[Text] = []
    for i in range(offset, min(offset + size.height, len(rows))):
        row = rows[i]
        line = Text()
        line.append(row.name, "reverse" if i == cursor else "")
        for part in (row.label, Text(row.overshoot or "", colours.ERROR), Text(row.note or "")):
            if part.plain:
                line.append("  ")
                line.append_text(part)
        lines.append(clip(line, size.width))
    return lines if size.width > 0 else []


class BarChart(Widget, can_focus=True):
    DEFAULT_CSS = """
    BarChart { width: 1fr; height: 1fr; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("j,down", "cursor_down", "Down", show=False),
        Binding("k,up", "cursor_up", "Up", show=False),
        Binding("g", "pending_top", "Top", show=False),
        Binding("home", "cursor_top", "Top", show=False),
        Binding("G,end", "cursor_bottom", "Bottom", show=False),
        Binding("enter", "choose", "Choose", show=False),
    ]

    class Chosen(Message):
        def __init__(self, key: str) -> None:
            super().__init__()
            self.key = key

    def __init__(self, hint: str, plain_when_small: bool = False) -> None:
        super().__init__()
        self.hint = hint
        self.plain_when_small = plain_when_small
        self.rows: list[BarRow] = []
        self.top = Decimal(0)
        self.ticks: list[Tick] = []
        self.empty = ""
        self.cursor = 0
        self._offset = 0
        self._pending_top = False

    @property
    def cursor_key(self) -> str | None:
        return self.rows[self.cursor].key if self.rows else None

    def show(
        self,
        rows: Sequence[BarRow],
        top: Decimal,
        ticks: Sequence[Tick],
        empty: str,
        cursor_key: str | None = None,
    ) -> None:
        keys = [r.key for r in rows]
        previous = self.cursor_key
        wanted = cursor_key if cursor_key in keys else previous
        self.cursor = keys.index(wanted) if wanted in keys else max(0, min(self.cursor, len(rows) - 1))
        self.rows = list(rows)
        self.top = top
        self.ticks = list(ticks)
        self.empty = empty
        self.refresh()

    def render(self) -> Text:
        size = self.size
        if not fits(size):
            if not self.plain_when_small:
                message = too_small_text(self.app.size, size, self.hint)
                return Text("\n").join(wrapped(message, size))
            return Text("\n").join(self._plain(size))
        if not self.rows:
            return Text("\n").join(wrapped(Text(self.empty), size))
        height = size.height - (1 if bar_layout(self.rows, self.ticks, size.width).axis else 0)
        self._offset = _scrolled(_items(self.rows, True), self.cursor, self._offset, height)
        return Text("\n").join(render_bars(self.rows, self.top, self.ticks, size, self.cursor, self._offset))

    def _plain(self, size: Size) -> list[Text]:
        if not self.rows:
            return wrapped(Text(self.empty), size)
        self._offset = _scrolled(_items(self.rows, False), self.cursor, self._offset, size.height)
        return render_plain(self.rows, size, self.cursor, self._offset)

    def on_key(self, event: Any) -> None:
        if event.key != "g":
            self._pending_top = False

    def _move(self, cursor: int) -> None:
        self.cursor = max(0, min(cursor, len(self.rows) - 1))
        self.refresh()

    def action_cursor_down(self) -> None:
        self._move(self.cursor + 1)

    def action_cursor_up(self) -> None:
        self._move(self.cursor - 1)

    def action_pending_top(self) -> None:
        if self._pending_top:
            self._pending_top = False
            self._move(0)
        else:
            self._pending_top = True

    def action_cursor_top(self) -> None:
        self._move(0)

    def action_cursor_bottom(self) -> None:
        self._move(len(self.rows) - 1)

    def action_choose(self) -> None:
        if self.rows:
            self.post_message(self.Chosen(self.rows[self.cursor].key))
