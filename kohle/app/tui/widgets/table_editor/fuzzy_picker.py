from collections.abc import Callable
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.fuzzy import Matcher
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList
from textual.widgets.option_list import Option


class FuzzyPicker(ModalScreen[bool]):
    """A filter input over a list of choices. It dismisses itself with `True`
    only when `attempt` accepts the choice, so a refused choice leaves it open
    with its filter text and highlight."""

    DEFAULT_CSS = """
    FuzzyPicker { align: center middle; }
    FuzzyPicker > Vertical { width: 60; height: auto; max-height: 20; border: round $accent; background: $surface; }
    FuzzyPicker Input { border: none; height: 1; padding: 0 1; }
    FuzzyPicker OptionList { height: auto; max-height: 14; border: none; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "cancel", "Cancel"),
        Binding("down", "move(1)", "Down", show=False),
        Binding("up", "move(-1)", "Up", show=False),
    ]

    def __init__(
        self,
        title: str,
        choices: list[tuple[str, Any]],
        current: Any,
        attempt: Callable[[Any, str], Exception | None],
    ) -> None:
        super().__init__()
        self.title = title
        self.choices = choices
        self.current = current
        self.attempt = attempt
        self.filter = Input(placeholder=title)
        self.options = OptionList()
        self.shown: list[int] = []

    def compose(self) -> ComposeResult:
        with Vertical():
            yield self.filter
            yield self.options

    def on_mount(self) -> None:
        self._fill("")
        self.filter.focus()

    def _ranked(self, query: str) -> list[int]:
        if not query:
            return list(range(len(self.choices)))
        matcher = Matcher(query)
        scored = [(matcher.match(label), i) for i, (label, _) in enumerate(self.choices)]
        return [i for score, i in sorted((s for s in scored if s[0] > 0), key=lambda s: (-s[0], s[1]))]

    def _fill(self, query: str) -> None:
        ranked = self.shown = self._ranked(query)
        self.options.clear_options()
        self.options.add_options([Option(self.choices[i][0]) for i in ranked])
        if not ranked:
            return
        at_current = [n for n, i in enumerate(ranked) if self.choices[i][1] == self.current]
        self.options.highlighted = at_current[0] if at_current and not query else 0

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self._fill(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        highlighted = self.options.highlighted
        if highlighted is None:
            return
        label, value = self.choices[self.shown[highlighted]]
        if self.attempt(value, label) is None:
            self.dismiss(True)

    def action_move(self, step: int) -> None:
        if step > 0:
            self.options.action_cursor_down()
        else:
            self.options.action_cursor_up()

    def action_cancel(self) -> None:
        self.dismiss(False)
