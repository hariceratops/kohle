"""The `?` popup: what the shell answers to right now, from Textual's own
resolution of the binding chain. Design `dev/design/tui-panes-layout.md` §3."""

from collections.abc import Callable, Mapping, Sequence
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import ActiveBinding, Binding, BindingType
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from kohle.app.tui.views import View
from kohle.app.tui.widgets.date_picker import CalendarPopup
from kohle.app.tui.widgets.range_bar import RangeBar

Section = tuple[str, list[tuple[str, str]]]


def keymap(
    active: Mapping[str, ActiveBinding], view: View, title: str, display: Callable[[Binding], str]
) -> list[Section]:
    """Group the active bindings into Everywhere and the view's own, one line
    per node and action with its keys joined."""
    everywhere: dict[tuple[int, str], tuple[list[str], str]] = {}
    inside: dict[tuple[int, str], tuple[list[str], str]] = {}
    for found in active.values():
        binding = found.binding
        if binding.system:
            continue
        target = inside if found.node is view or view in found.node.ancestors else everywhere
        keys, _ = target.setdefault((id(found.node), binding.action), ([], binding.description or binding.action))
        keys.append(display(binding))
    sections: list[Section] = []
    for heading, lines in (("Everywhere", everywhere), (title, inside)):
        if lines:
            sections.append((heading, [(" ".join(keys), what) for keys, what in lines.values()]))
    return sections


def calendar_keys(display: Callable[[Binding], str]) -> Section:
    """What opens the calendar and what it answers to. Static: the help cannot
    be opened from inside the calendar, and listing it is how the keys are learnt."""
    rows: list[tuple[str, str]] = []
    opening = [b for b in Binding.make_bindings(RangeBar.BINDINGS) if b.action == "calendar"]
    for bindings in (opening, Binding.make_bindings(CalendarPopup.BINDINGS)):
        by_action: dict[str, tuple[list[str], str]] = {}
        for binding in bindings:
            keys, _ = by_action.setdefault(binding.action, ([], binding.description))
            keys.append(display(binding))
        rows += [(" ".join(keys), what) for keys, what in by_action.values()]
    return "Calendar", rows


class _Scroll(VerticalScroll, can_focus=False):
    pass


class HelpPopup(ModalScreen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "dismiss", "Close"),
        Binding("question_mark", "dismiss", "Close"),
        Binding("j,down", "scroll(1)", "Down"),
        Binding("k,up", "scroll(-1)", "Up"),
    ]

    DEFAULT_CSS = """
    HelpPopup { align: center middle; background: transparent; }
    HelpPopup #help {
        width: auto; max-width: 76; height: auto; max-height: 90%;
        border: round $foreground; background: $surface; padding: 0 1;
    }
    HelpPopup #help-text { width: auto; }
    """

    def __init__(self, sections: Sequence[Section]) -> None:
        super().__init__()
        self.sections = list(sections)

    def compose(self) -> ComposeResult:
        with _Scroll(id="help"):
            yield Static(self._text(), id="help-text")

    def _text(self) -> Text:
        width = max((len(keys) for _, rows in self.sections for keys, _ in rows), default=0)
        text = Text()
        for index, (heading, rows) in enumerate(self.sections):
            if index:
                text.append("\n")
            text.append(f"{heading}\n", style="bold")
            for keys, what in rows:
                text.append(f"{keys.rjust(width)}  {what}\n")
        text.rstrip()
        return text

    def action_scroll(self, step: int) -> None:
        scroll = self.query_one("#help", VerticalScroll)
        if step > 0:
            scroll.scroll_down(animate=False)
        else:
            scroll.scroll_up(animate=False)
