"""Accounts as two panes, the right one following the cursor.

Design §4, §8.3, issue 169."""

from datetime import date
from pathlib import Path

import pytest
import time_machine
from click.testing import CliRunner

from kohle.app.cli.cli import cli as kohle_cli
from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views import accounts as accounts_module
from kohle.app.tui.views import statement as statement_module
from kohle.app.tui.views.accounts import AccountsView
from kohle.app.tui.views.statement import NO_ACCOUNT, StatementPane
from kohle.app.tui.widgets.table_editor.fuzzy_picker import FuzzyPicker
from kohle.core.result import Result
from kohle.domain.domain_errors import AccountError, DeviceIsReader
from kohle.domain.models import AccountType
from kohle.use_cases.accounts import AddAccount, ListAccount
from kohle.use_cases.journal import QueryAccountStatement
from tests.test_tui_account_lines import _cli_cells, _same_cells
from tests.tui_helpers import cli, drive, help_lines, status, table, table_rows, until

TODAY = date(2026, 3, 30)


def _seed(session_factory) -> KohleApp:
    AddAccount(session_factory()).execute("Assets", AccountType.asset).unwrap()
    AddAccount(session_factory()).execute("Checking", AccountType.asset, None, "Assets").unwrap()
    AddAccount(session_factory()).execute("Savings", AccountType.asset, None, "Assets").unwrap()
    AddAccount(session_factory()).execute("Groceries", AccountType.expense).unwrap()
    for source, day, description, amount in (
        ("Checking", "2026-03-05", "market", "12.50"),
        ("Savings", "2026-03-06", "interest", "3"),
        ("Savings", "2026-03-08", "gift", "8"),
    ):
        result = cli(["record", day, description, amount, "--from", source, "--to", "Groceries"], session_factory)
        assert result.exit_code == 0, result.output
    return KohleApp(session_factory, Path("test.db"), None)


def _pane(app: KohleApp) -> StatementPane:
    return app.shell.query_one(StatementPane)


def _heading(app: KohleApp) -> str:
    return str(_pane(app).heading.content)


def _view(app: KohleApp) -> AccountsView:
    return app.shell.query_one(AccountsView)


def _names(app: KohleApp) -> list[str]:
    return [row[0].strip(" ▾▸") for row in table_rows(app, "accounts")]


def _counting(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    queries: list[object] = []
    real = statement_module.QueryAccountStatement

    def counting(session):
        queries.append(session)
        return real(session)

    monkeypatch.setattr(statement_module, "QueryAccountStatement", counting)
    return queries


def _run(app: KohleApp, scenario) -> None:
    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_j_shows_the_next_accounts_lines_as_the_cli_does(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("j", "j")
        await until(pilot, lambda: _heading(app) == "Savings")
        expected = cli(["ledger-entries", "list", "Savings", "--from", "2026-03-01", "--to", "2026-03-30"], session_factory).output
        assert "interest" in expected
        assert [row[1] for row in table_rows(app, "accounts", 1)] == ["interest", "gift"]
        await pilot.press("k")
        await until(pilot, lambda: _heading(app) == "Checking")
        _same_cells(table_rows(app, "accounts", 1), _cli_cells(session_factory, "2026-03-01", "2026-03-30"))

    _run(app, scenario)


def test_a_burst_reads_nothing_until_the_cursor_stops(session_factory, monkeypatch) -> None:
    app = _seed(session_factory)
    monkeypatch.setattr(accounts_module, "FOLLOW_DELAY", 60)
    queries = _counting(monkeypatch)

    async def scenario(pilot) -> None:
        loaded = len(queries)
        await pilot.press("j", "j", "j", "j")
        await pilot.pause()
        assert len(queries) == loaded
        assert _heading(app) == "Assets"
        _view(app).follow_cursor()
        assert len(queries) == loaded + 1
        assert _heading(app) == "Groceries"

    _run(app, scenario)


def test_a_burst_ends_on_the_highlighted_account_with_the_real_delay(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("j", "j")
        await until(pilot, lambda: _heading(app) == "Savings")
        assert [row[1] for row in table_rows(app, "accounts", 1)] == ["interest", "gift"]

    _run(app, scenario)


def test_a_reload_wins_over_a_pending_follow(session_factory, monkeypatch) -> None:
    app = _seed(session_factory)
    monkeypatch.setattr(accounts_module, "FOLLOW_DELAY", 60)
    queries = _counting(monkeypatch)

    async def scenario(pilot) -> None:
        loaded = len(queries)
        await pilot.press("j", "r")
        await pilot.pause()
        assert len(queries) == loaded + 1
        assert _heading(app) == "Checking"
        assert _view(app)._follow is None

    _run(app, scenario)


def test_a_filter_matching_nothing_shows_the_message(session_factory, monkeypatch) -> None:
    app = _seed(session_factory)
    queries = _counting(monkeypatch)

    async def scenario(pilot) -> None:
        loaded = len(queries)
        await pilot.press("slash", *"zzz")
        await until(pilot, lambda: _heading(app) == NO_ACCOUNT)
        assert table_rows(app, "accounts", 1) == []
        assert len(queries) == loaded
        assert status(app) == ""

    _run(app, scenario)


def test_enter_toggles_a_parent_and_does_nothing_on_a_leaf(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("enter")
        assert _names(app) == ["Assets", "Assets", "Expenses", "Groceries"]
        await pilot.press("enter")
        assert _names(app) == ["Assets", "Assets", "Checking", "Savings", "Expenses", "Groceries"]
        await pilot.press("j", "enter")
        assert _names(app) == ["Assets", "Assets", "Checking", "Savings", "Expenses", "Groceries"]
        assert app.shell._current == "accounts"
        await pilot.press("l", "enter")
        assert app.shell._current == "accounts"

    _run(app, scenario)


def test_l_and_h_move_between_panes_and_the_arrows_mirror_them(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        tree, lines = table(app, "accounts").grid, table(app, "accounts", 1).grid
        assert app.focused is tree
        await pilot.press("j", "l")
        assert app.focused is lines
        await pilot.press("h")
        assert app.focused is tree
        assert tree.cursor_row == 2
        await pilot.press("right")
        assert app.focused is lines
        await pilot.press("left")
        assert app.focused is tree

    _run(app, scenario)


def test_h_and_l_type_into_an_open_filter_and_range_field(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        tree = table(app, "accounts").grid
        await pilot.press("slash", "h", "l")
        assert table(app, "accounts").filter_input.value == "hl"
        assert app.focused is table(app, "accounts").filter_input
        await pilot.press("escape")
        assert app.focused is tree
        await pilot.press("f")
        bar = _pane(app).bar
        bar.start_input.value = ""
        await pilot.press("h", "l")
        assert bar.start_input.value == "hl"
        assert app.focused is bar.start_input

    _run(app, scenario)


def test_tab_reaches_the_range_fields_and_the_lines(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        bar = _pane(app).bar
        await pilot.press("tab")
        assert app.focused is bar.start_input
        await pilot.press("tab")
        assert app.focused is bar.end_input
        await pilot.press("tab")
        assert app.focused is table(app, "accounts", 1).grid
        await pilot.press("shift+tab")
        assert app.focused is bar.end_input

    _run(app, scenario)


def test_accounts_opens_with_the_tree_focused_and_the_cursors_differ(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        tree, lines = table(app, "accounts").grid, table(app, "accounts", 1).grid
        await pilot.press("l")
        await pilot.press("2", "1")
        assert app.focused is tree
        focused = tree.get_component_rich_style("datatable--cursor")
        blurred = lines.get_component_rich_style("datatable--cursor")
        assert focused.reverse and not focused.dim
        assert blurred.reverse and blurred.dim

    _run(app, scenario)


def test_an_empty_ledger_shows_the_message(session_factory, monkeypatch) -> None:
    app = KohleApp(session_factory, Path("test.db"), None)
    queries = _counting(monkeypatch)

    async def scenario(pilot) -> None:
        assert _heading(app) == NO_ACCOUNT
        assert table_rows(app, "accounts", 1) == []
        assert not queries

    _run(app, scenario)


def test_a_parent_shows_its_name_and_no_lines(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        assert _heading(app) == "Assets"
        assert table_rows(app, "accounts", 1) == []
        assert status(app) == ""

    _run(app, scenario)


def test_the_range_survives_moving_the_cursor_refresh_and_leaving(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        bar = _pane(app).bar
        await pilot.press("left_square_bracket")
        shifted = (bar.start_input.value, bar.end_input.value)
        assert shifted == ("2026-01-30", "2026-02-28")
        await pilot.press("j", "r", "2", "1")
        await pilot.pause()
        assert (bar.start_input.value, bar.end_input.value) == shifted
        await pilot.press("l", "right_square_bracket")
        assert (bar.start_input.value, bar.end_input.value) == ("2026-03-01", "2026-03-30")
        await pilot.press("f")
        assert app.focused is bar.start_input

    _run(app, scenario)


def test_both_panes_reload_after_a_write(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("j")
        await until(pilot, lambda: _heading(app) == "Checking")
        await pilot.press("e", "ctrl+u", *"Current", "enter")
        await pilot.pause()
        assert _names(app)[2] == "Current"
        assert _heading(app) == "Current"
        assert len(table_rows(app, "accounts", 1)) == 1
        await pilot.press("u")
        await pilot.pause()
        assert _heading(app) == "Checking"
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert _heading(app) == "Current"

    _run(app, scenario)


def test_a_failed_read_empties_only_the_right_pane(session_factory, monkeypatch) -> None:
    app = _seed(session_factory)
    original = QueryAccountStatement.execute

    async def scenario(pilot) -> None:
        await pilot.press("j")
        await until(pilot, lambda: _heading(app) == "Checking")
        monkeypatch.setattr(QueryAccountStatement, "execute", lambda self, *a: Result.err(AccountError("the read failed")))
        await pilot.press("r")
        assert status(app) == "the read failed"
        assert table_rows(app, "accounts", 1) == []
        assert len(table_rows(app, "accounts")) == 6
        monkeypatch.setattr(QueryAccountStatement, "execute", original)
        await pilot.press("r")
        assert len(table_rows(app, "accounts", 1)) == 1

    _run(app, scenario)


def test_a_reader_browses_both_panes_and_refuses_edits(session_factory) -> None:
    app = _seed(session_factory)
    app.reader = DeviceIsReader(Path("config.toml"))
    before = cli(["history"], session_factory).output

    async def scenario(pilot) -> None:
        await pilot.press("j")
        await until(pilot, lambda: _heading(app) == "Checking")
        await pilot.press("e")
        assert not table(app, "accounts").busy
        assert status(app) == str(app.reader)
        await pilot.press("l", "e")
        assert not table(app, "accounts", 1).busy
        assert status(app) == str(app.reader)

    _run(app, scenario)
    assert cli(["history"], session_factory).output == before
    assert CliRunner().invoke(kohle_cli, ["account", "list"], obj=session_factory).exit_code == 0


def test_the_tree_shows_the_indented_name_and_the_iban(session_factory) -> None:
    app = _seed(session_factory)
    assert cli(["account", "set-iban", "Checking", "DE89370400440532013000"], session_factory).exit_code == 0

    async def scenario(pilot) -> None:
        assert table_rows(app, "accounts") == [
            ["▾ Assets", "asset", "-"],
            ["  ▾ Assets", "asset", "-"],
            ["      Checking", "asset", "DE89370400440532013000"],
            ["      Savings", "asset", "-"],
            ["▾ Expenses", "expense", "-"],
            ["    Groceries", "expense", "-"],
        ]

    _run(app, scenario)


def _tree(session_factory) -> list[tuple[str, str | None]]:
    return [(a.name, a.parent_name) for a in ListAccount(session_factory()).execute().unwrap()]


def test_m_moves_the_account_as_the_cli_does_and_u_undoes_it(session_factory) -> None:
    app = _seed(session_factory)
    before = _tree(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("G")
        assert _names(app)[-1] == "Groceries"
        await pilot.press("m")
        await pilot.pause()
        picker = app.screen
        assert isinstance(picker, FuzzyPicker)
        assert picker.choices[0] == ("(top level)", None)
        await pilot.press(*"assets", "enter")
        await pilot.pause()
        assert status(app) == "Moved Groceries under Assets"
        moved = _tree(session_factory)
        assert ("Groceries", "Assets") in moved
        await pilot.press("u")
        await pilot.pause()
        assert _tree(session_factory) == before
        runner = cli(["account", "move", "Groceries", "Assets"], session_factory)
        assert runner.exit_code == 0, runner.output
        assert _tree(session_factory) == moved

    _run(app, scenario)


def test_m_from_the_right_pane_does_nothing_and_the_help_does_not_list_it(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        assert "m" in [key for key, _ in await help_lines(pilot)]
        await pilot.press("l")
        assert "m" not in [key for key, _ in await help_lines(pilot)]
        await pilot.press("m")
        await pilot.pause()
        assert app.screen is app.shell
        assert not table(app, "accounts").busy

    _run(app, scenario)


def test_the_shell_keys_and_the_palette_do_nothing_while_the_picker_is_open(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("m")
        await pilot.pause()
        assert isinstance(app.screen, FuzzyPicker)
        await pilot.press("2", "ctrl+p", "ctrl+r")
        await pilot.pause()
        assert isinstance(app.screen, FuzzyPicker)
        assert app.shell.query_one(AccountsView).display
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is app.shell

    _run(app, scenario)


def test_m_on_a_reader_device_is_refused_before_the_picker_opens(session_factory) -> None:
    reader = DeviceIsReader(Path("config.toml"))
    _seed(session_factory)
    app = KohleApp(session_factory, Path("test.db"), reader)

    async def scenario(pilot) -> None:
        await pilot.press("m")
        await pilot.pause()
        assert status(app) == str(reader)
        assert app.screen is app.shell
        assert not table(app, "accounts").busy

    _run(app, scenario)


def _tree_share(app) -> float:
    tree = app.shell.query_one("#accounts-tree")
    return tree.size.width / (tree.size.width + app.shell.query_one("StatementPane").size.width)


def test_the_tree_takes_30_percent_and_resizes_in_steps_within_limits(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        assert abs(_tree_share(app) - 0.30) < 0.03
        await pilot.press("greater_than_sign")
        await pilot.pause()
        assert abs(_tree_share(app) - 0.35) < 0.03
        for _ in range(20):
            await pilot.press("greater_than_sign")
        await pilot.pause()
        assert abs(_tree_share(app) - 0.70) < 0.03
        for _ in range(30):
            await pilot.press("less_than_sign")
        await pilot.pause()
        assert abs(_tree_share(app) - 0.15) < 0.03

    drive(app, scenario)


def test_the_tree_width_survives_leaving_accounts_and_the_help_lists_the_keys(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("greater_than_sign", "greater_than_sign", "2", "1")
        await pilot.pause()
        assert abs(_tree_share(app) - 0.40) < 0.03
        lines = await help_lines(pilot)
        assert any("<" in keys and "Narrow" in what for keys, what in lines)
        assert any(">" in keys and "Widen" in what for keys, what in lines)

    drive(app, scenario)


def test_the_tree_puts_each_type_under_a_heading_in_order_with_names_sorted(session_factory) -> None:
    for name, kind, parent in (
        ("Salary", "income", None),
        ("Food", "expense", None),
        ("Loan", "liability", None),
        ("Bank", "asset", None),
        ("Zeta", "asset", "Bank"),
        ("Alpha", "asset", "Bank"),
    ):
        args = ["account", "add", name, "--type", kind, *(["--parent", parent] if parent else [])]
        assert cli(args, session_factory).exit_code == 0
    app = KohleApp(session_factory, Path("test.db"), None)

    async def scenario(pilot) -> None:
        rows = table_rows(app, "accounts")
        assert [(r[0].strip(" ▾▸"), r[1]) for r in rows] == [
            ("Income", "income"),
            ("Salary", "income"),
            ("Assets", "asset"),
            ("Bank", "asset"),
            ("Alpha", "asset"),
            ("Zeta", "asset"),
            ("Liabilities", "liability"),
            ("Loan", "liability"),
            ("Expenses", "expense"),
            ("Food", "expense"),
        ]

    _run(app, scenario)


def test_the_tree_opens_on_the_first_account_not_its_heading(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        assert table(app, "accounts").grid.cursor_row == 1
        assert _heading(app) == "Assets"

    _run(app, scenario)


def test_a_heading_shows_no_lines_and_cannot_be_edited_or_moved(session_factory) -> None:
    app = _seed(session_factory)
    before = _tree(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("k")
        _view(app).follow_cursor()
        await pilot.pause()
        assert table(app, "accounts").chosen_row().name == "Assets"
        assert _heading(app) == NO_ACCOUNT
        assert table_rows(app, "accounts", 1) == []
        for key in ("e", "m"):
            await pilot.press(key)
            await pilot.pause()
            assert status(app) == "This row cannot be edited"
            assert not table(app, "accounts").busy
            assert not isinstance(app.screen, FuzzyPicker)
            app.shell.status_bar.show("")
        assert _tree(session_factory) == before

    _run(app, scenario)


def test_the_parent_picker_lists_accounts_and_no_heading(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("G", "m")
        await pilot.pause()
        picker = app.screen
        assert isinstance(picker, FuzzyPicker)
        assert [name for name, _ in picker.choices] == ["(top level)", "Assets", "Checking", "Savings"]

    _run(app, scenario)
