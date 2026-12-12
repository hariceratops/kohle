from importlib.metadata import version

from rich.text import Text
from textual.app import ComposeResult
from textual.widgets import Static

from kohle.app.tui.views import View
from kohle.infrastructure.device_config import config_path


class AboutView(View):
    """Where this kohle runs: the facts the header used to carry, and the
    files it reads, so a wrong ledger is seen before anything is imported."""

    DEFAULT_CSS = "AboutView { padding: 1 2; }"

    def compose(self) -> ComposeResult:
        yield Static(id="about-facts")

    def reload(self) -> None:
        mode = "reader (browse only)" if self.kohle.reader is not None else "writer"
        facts = (
            ("Version", version("kohle")),
            ("Ledger", str(self.kohle.ledger)),
            ("Config", str(config_path())),
            ("Mode", mode),
        )
        lines = Text()
        for name, value in facts:
            lines.append(f"{name:<8}", style="bold")
            lines.append(f"{value}\n")
        self.query_one("#about-facts", Static).update(lines)

    def focus_table(self) -> None:
        pass
