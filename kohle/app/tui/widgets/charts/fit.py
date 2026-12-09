"""The minimum chart size, the message below it and cell-safe clipping.

Design `dev/design/tui-graphs.md` §3.1."""

from rich.console import Console
from rich.text import Text
from textual.geometry import Size

MIN_SIZE = Size(40, 10)

_console = Console()


def fits(region: Size) -> bool:
    return region.width >= MIN_SIZE.width and region.height >= MIN_SIZE.height


def too_small_text(terminal: Size, region: Size, hint: str) -> Text:
    need_w = terminal.width + max(0, MIN_SIZE.width - region.width)
    need_h = terminal.height + max(0, MIN_SIZE.height - region.height)
    message = f"Too small for the chart: make the terminal at least {need_w}x{need_h} (it is {terminal.width}x{terminal.height})."
    return Text(f"{message} {hint}" if hint else message)


def clip(text: Text, width: int) -> Text:
    if width <= 0:
        return Text()
    clipped = text.copy()
    clipped.truncate(width, overflow="ellipsis")
    return clipped


def wrapped(text: Text, size: Size) -> list[Text]:
    """`text` folded to the width and cut to the height."""
    if size.width <= 0:
        return []
    return [clip(line, size.width) for line in text.wrap(_console, size.width, overflow="fold")][: size.height]
