import sys

from textual.app import App
from textual.containers import Vertical
from textual.widgets import Footer, Static

from kohle.db.connection import ledger_mode, ledger_path
from kohle.db.schema import open_ledger
from kohle.infrastructure.device_config import load_device_config


class KohleApp(App):
    def __init__(self, make_session):
        super().__init__()
        self.make_session = make_session

    def compose(self):
        with Vertical():
            yield Static("Welcome to Kohle!", id="welcome", expand=True)
            yield Footer()


def main():
    loaded = load_device_config()
    if loaded.is_err:
        sys.exit(str(loaded.unwrap_err()))
    config = loaded.unwrap()
    opened = open_ledger(ledger_path(config), ledger_mode(config))
    if opened.is_err:
        sys.exit(str(opened.unwrap_err()))
    KohleApp(opened.unwrap()).run()


if __name__ == "__main__":
    main()
