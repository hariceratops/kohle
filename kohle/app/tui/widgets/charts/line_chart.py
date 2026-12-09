"""Lines over dates, drawn in braille on Rich `Text`.

Design `dev/design/tui-graphs.md` §3.4."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import groupby, pairwise

from rich.text import Text
from textual.geometry import Size
from textual.widget import Widget

from kohle.app.tui import colours
from kohle.app.tui.widgets.charts.fit import fits, too_small_text, wrapped

LABEL_PLOT_MIN = Size(20, 4)
MID_LABEL_ROWS = 5
_DOT_BITS = ((0x01, 0x02, 0x04, 0x40), (0x08, 0x10, 0x20, 0x80))


@dataclass(frozen=True, slots=True)
class LinePoint:
    on: date
    value: Decimal
    style: str


@dataclass(frozen=True, slots=True)
class LineSeries:
    points: Sequence[LinePoint]
    style: str


@dataclass(frozen=True, slots=True)
class _Cell:
    bits: int
    style: str


def _dots(a: tuple[int, int], b: tuple[int, int]) -> list[tuple[int, int]]:
    """Bresenham's line between two dots, both ends included."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    step_x, step_y = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    out = []
    while True:
        out.append((x0, y0))
        if (x0, y0) == (x1, y1):
            return out
        doubled = 2 * err
        if doubled >= dy:
            err += dy
            x0 += step_x
        if doubled <= dx:
            err += dx
            y0 += step_y


def _style_of(point_styles: list[str], series_style: str) -> str:
    if colours.ESTIMATE in point_styles:
        return colours.ESTIMATE
    return next((s for s in point_styles if s), series_style)


def _plot(series: Sequence[LineSeries], cells_w: int, cells_h: int, low: Decimal, high: Decimal) -> list[list[_Cell | None]]:
    grid_w, grid_h = cells_w * 2, cells_h * 4
    days = [p.on.toordinal() for s in series for p in s.points]
    first, last = min(days), max(days)

    def at(point: LinePoint) -> tuple[int, int]:
        x = (grid_w - 1) // 2 if first == last else round((point.on.toordinal() - first) * (grid_w - 1) / (last - first))
        return x, round((high - point.value) / (high - low) * (grid_h - 1))

    plot: list[list[_Cell | None]] = [[None] * cells_w for _ in range(cells_h)]
    for one in series:
        dots = [at(p) for p in one.points]
        owned: dict[tuple[int, int], list[str]] = {}
        for (x, y), point in zip(dots, one.points, strict=True):
            owned.setdefault((x // 2, y // 4), []).append(point.style)
        lit = {dot for a, b in pairwise(dots) for dot in _dots(a, b)} | set(dots)
        bits: dict[tuple[int, int], int] = {}
        for x, y in lit:
            bits[x // 2, y // 4] = bits.get((x // 2, y // 4), 0) | _DOT_BITS[x % 2][y % 4]
        for (cx, cy), mask in bits.items():
            current = plot[cy][cx]
            if current is None:
                plot[cy][cx] = _Cell(mask, _style_of(owned.get((cx, cy), []), one.style))
            else:
                plot[cy][cx] = _Cell(current.bits | mask, current.style)
    return plot


def _row(cells: list[_Cell | None]) -> Text:
    line = Text()
    for style, run in groupby(cells, key=lambda c: "" if c is None else c.style):
        line.append("".join(" " if c is None else chr(0x2800 + c.bits) for c in run), style=style)
    return line


def render_lines(series: Sequence[LineSeries], size: Size) -> list[Text]:
    if size.width <= 0 or size.height <= 0 or not any(s.points for s in series):
        return []
    values = [p.value for s in series for p in s.points]
    low, high = min(values), max(values)
    if low == high:
        low, high = low - 1, high + 1
    days = [p.on for s in series for p in s.points]
    first, last = min(days), max(days)

    label_w = max(len(f"{high:.2f}"), len(f"{low:.2f}"))
    plot_w, plot_h = size.width - label_w - 1, size.height - 2
    if plot_w < LABEL_PLOT_MIN.width or plot_h < LABEL_PLOT_MIN.height:
        return [_row(r) for r in _plot(series, size.width, size.height, low, high)]

    rows = [_row(r) for r in _plot(series, plot_w, plot_h, low, high)]
    names = {0: f"{high:.2f}", plot_h - 1: f"{low:.2f}"}
    if plot_h >= MID_LABEL_ROWS:
        names[plot_h // 2] = f"{(high + low) / 2:.2f}"
    lines = []
    for i, row in enumerate(rows):
        line = Text(f"{names.get(i, ''):>{label_w}}{'┤' if i in names else '│'}")
        line.append_text(row)
        lines.append(line)
    lines.append(Text(" " * label_w + "└" + "─" * plot_w))
    left, right = first.isoformat(), last.isoformat()
    dates = f"{left:<{plot_w}}" if first == last else f"{left}{right:>{plot_w - len(left)}}"
    lines.append(Text(" " * (label_w + 1) + dates))
    return lines


class LineChart(Widget, can_focus=True):
    DEFAULT_CSS = """
    LineChart { width: 1fr; height: 1fr; }
    """

    def __init__(self, hint: str) -> None:
        super().__init__()
        self.hint = hint
        self.series: list[LineSeries] = []
        self.empty = ""

    def show(self, series: Sequence[LineSeries], empty: str) -> None:
        self.series = list(series)
        self.empty = empty
        self.refresh()

    def render(self) -> Text:
        size = self.size
        if not fits(size):
            return Text("\n").join(wrapped(too_small_text(self.app.size, size, self.hint), size))
        if not any(s.points for s in self.series):
            return Text("\n").join(wrapped(Text(self.empty), size))
        return Text("\n").join(render_lines(self.series, size))
