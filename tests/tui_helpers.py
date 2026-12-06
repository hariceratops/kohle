"""Helpers for driving the TUI under pytest.

Design `dev/design/tui-wiring.md` §8.1."""


def drive(app, scenario):
    # TODO: `drive(app, scenario)`: run `asyncio.run` around `app.run_test(size=(140, 40))` inside an ordinary test
    raise NotImplementedError


def table_rows(app, view_id):
    # TODO: plain text of every visible cell
    raise NotImplementedError


def status(app):
    # TODO: the status bar text
    raise NotImplementedError


def cli(args, obj):
    # TODO: `CliRunner().invoke(cli, args, obj=obj)` for side-by-side checks
    raise NotImplementedError
