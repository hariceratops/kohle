"""Startup and shell.

Design §8.1, issue 153."""

import os
from pathlib import Path

import pytest
from click.testing import CliRunner
from textual.command import CommandList
from textual.widgets import ContentSwitcher, Footer, TabbedContent, TabPane, Tabs

from kohle.app.cli.cli import cli as kohle_cli
from kohle.app.tui import tui
from kohle.app.tui.help import HelpPopup
from kohle.app.tui.tui import KohleApp, startup
from kohle.app.tui.views.import_statement import ImportDialog
from kohle.core.result import Result
from kohle.domain.domain_errors import AccountError, DeviceIsReader
from kohle.domain.models import AccountType
from kohle.use_cases.accounts import AddAccount, ListAccount
from tests.tui_helpers import cli, drive, status, table, table_rows, until

BEHIND = "d4e7a8c15b92"


@pytest.fixture
def ledger(write_init_toml, run_init) -> None:
    write_init_toml('state = "BW"\n')
    assert run_init().exit_code == 0


def _cli_add(name: str, *args: str) -> None:
    result = CliRunner().invoke(kohle_cli, ["account", "add", name, *args])
    assert result.exit_code == 0, result.output


def _seed(session_factory) -> KohleApp:
    for name, iban, parent in (
        ("Assets", None, None),
        ("Savings", None, "Assets"),
        ("Checking", "DE89370400440532013000", "Assets"),
        ("Groceries", None, None),
    ):
        kind = AccountType.expense if name == "Groceries" else AccountType.asset
        AddAccount(session_factory()).execute(name, kind, iban, parent).unwrap()
    return KohleApp(session_factory, Path("test.db"), None)


def _names(app: KohleApp) -> list[str]:
    return [row[0].strip(" ▾▸") for row in table_rows(app, "accounts")]


def test_starts_and_shows_the_accounts_tree(ledger) -> None:
    _cli_add("Assets", "--type", "asset")
    _cli_add("Checking", "--type", "asset", "--iban", "DE89370400440532013000", "--parent", "Assets")
    app = startup().unwrap()

    async def scenario(pilot) -> None:
        assert table_rows(app, "accounts") == [
            ["▾ Assets", "asset", "-"],
            ["  ▾ Assets", "asset", "-"],
            ["      Checking", "asset", "DE89370400440532013000"],
            ["    People", "asset", "-"],
        ]

    drive(app, scenario)


def test_behind_ledger_exits_with_the_cli_message(capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    db = Path(os.environ["KOHLE_DB"])
    db.parent.mkdir(parents=True)
    db.touch()
    from alembic import command

    from kohle.db.schema import alembic_config

    command.upgrade(alembic_config(), BEHIND)
    expected = CliRunner().invoke(kohle_cli, ["account", "list"])
    monkeypatch.setattr(tui, "KohleApp", lambda *a: pytest.fail("no screen is built on failure"))

    with pytest.raises(SystemExit) as exited:
        tui.main()

    assert exited.value.code == f"Error: {expected.output.removeprefix('Error: ').rstrip()}"
    assert "is at revision" in str(exited.value.code)
    assert "migrate" in str(exited.value.code)
    assert capsys.readouterr().out == ""


def test_missing_ledger_exits_with_the_cli_message() -> None:
    expected = CliRunner().invoke(kohle_cli, ["account", "list"]).output.rstrip()

    with pytest.raises(SystemExit) as exited:
        tui.main()

    assert exited.value.code == expected


def test_a_reader_device_shows_the_badge(ledger, write_config) -> None:
    writer = startup().unwrap()
    write_config('ledger.mode = "reader"\n')
    reader = startup().unwrap()

    async def badge(pilot, app=None) -> str:
        return str(pilot.app.shell.query_one("#header").render())

    assert "READER" not in drive(writer, badge)
    assert "READER" in drive(reader, badge)
    assert isinstance(reader.reader, DeviceIsReader)
    assert writer.reader is None


def test_header_names_the_view_and_not_the_ledger_path(session_factory) -> None:
    app = KohleApp(session_factory, Path("/ledgers/home.db"), None)

    async def scenario(pilot) -> None:
        header = str(app.shell.query_one("#header").render())
        assert "Accounts" in header
        assert "/ledgers/home.db" not in header

    drive(app, scenario)


def test_footer_hints_only_the_palette_and_help(session_factory) -> None:
    app = KohleApp(session_factory, Path("/ledgers/home.db"), None)

    async def scenario(pilot) -> None:
        assert str(app.shell.query_one("#hint").render()) == ": palette  ? keys"

    drive(app, scenario)


def test_about_shows_version_ledger_config_and_mode(session_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", "/cfg")
    app = KohleApp(session_factory, Path("/ledgers/home.db"), DeviceIsReader(Path("/cfg/kohle/config.toml")))

    async def scenario(pilot) -> None:
        await pilot.press("6")
        text = str(app.shell.query_one("#about-facts").content)
        assert "0.1.0" in text
        assert "/ledgers/home.db" in text
        assert "/cfg/kohle/config.toml" in text
        assert "reader" in text
        assert "About" in str(app.shell.query_one("#header").render())

    drive(app, scenario)


def test_error_shows_in_status_bar_and_tui_stays_up(session_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    app = _seed(session_factory)
    original = ListAccount.execute

    async def scenario(pilot) -> None:
        assert _names(app) == ["Assets", "Assets", "Checking", "Savings", "Expenses", "Groceries"]
        monkeypatch.setattr(ListAccount, "execute", lambda self: Result.err(AccountError("the ledger is on fire")))
        await pilot.press("r")
        assert status(app) == "the ledger is on fire"
        assert table_rows(app, "accounts") == []
        monkeypatch.setattr(ListAccount, "execute", original)
        await pilot.press("r")
        assert len(table_rows(app, "accounts")) == 6

    drive(app, scenario)


def test_an_unexpected_exception_value_is_shown_too(session_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    app = _seed(session_factory)
    monkeypatch.setattr(ListAccount, "execute", lambda self: Result.err(RuntimeError("disk gone")))

    async def scenario(pilot) -> None:
        assert status(app) == "disk gone"
        await pilot.press("r")
        assert status(app) == "disk gone"

    drive(app, scenario)


def test_refresh_reloads_the_screen(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        assert "Rent" not in _names(app)
        AddAccount(session_factory()).execute("Rent", AccountType.expense).unwrap()
        assert "Rent" not in _names(app)
        await pilot.press("r")
        assert "Rent" in _names(app)

    drive(app, scenario)


def test_browsing_leaves_list_operations_unchanged(session_factory) -> None:
    app = _seed(session_factory)
    before = cli(["list-operations"], session_factory).output

    async def scenario(pilot) -> None:
        for key in ("j", "k", "h", "l", "G", "g", "g", "slash", "a", "escape", "r", "r", "question_mark", "escape", "2", "3", "4", "5", "1", "escape", "escape"):
            await pilot.press(key)

    drive(app, scenario)

    assert cli(["list-operations"], session_factory).output == before


def test_browsing_leaves_list_operations_unchanged_on_a_reader(session_factory) -> None:
    app = _seed(session_factory)
    app.reader = DeviceIsReader(Path("config.toml"))
    before = cli(["list-operations"], session_factory).output

    async def scenario(pilot) -> None:
        for key in ("j", "k", "h", "l", "G", "g", "g", "slash", "a", "escape", "r", "r", "question_mark", "escape", "2", "3", "4", "5", "1", "escape", "escape"):
            await pilot.press(key)

    drive(app, scenario)

    assert cli(["list-operations"], session_factory).output == before


def test_vim_keys_move_the_cursor(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        grid = table(app, "accounts").grid
        assert grid.cursor_row == 1
        await pilot.press("j")
        assert grid.cursor_row == 2
        await pilot.press("down")
        assert grid.cursor_row == 3
        await pilot.press("G")
        assert grid.cursor_row == 5
        await pilot.press("k")
        assert grid.cursor_row == 4
        await pilot.press("up")
        await pilot.press("g", "g")
        assert grid.cursor_row == 0
        await pilot.press("end")
        assert grid.cursor_row == 5
        await pilot.press("home")
        assert grid.cursor_row == 0

    drive(app, scenario)


def test_a_lone_g_followed_by_another_key_does_not_jump(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        grid = table(app, "accounts").grid
        await pilot.press("G", "g", "k", "g")
        assert grid.cursor_row == 4

    drive(app, scenario)


def test_collapse_and_expand_the_tree(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("enter")
        assert _names(app) == ["Assets", "Assets", "Expenses", "Groceries"]
        assert table_rows(app, "accounts")[1][0] == "  ▸ Assets"
        await pilot.press("enter")
        assert _names(app) == ["Assets", "Assets", "Checking", "Savings", "Expenses", "Groceries"]
        await pilot.press("j", "enter")
        assert len(table_rows(app, "accounts")) == 6
        assert app.shell._current == "accounts"
        assert table(app, "accounts").grid.cursor_row == 2

    drive(app, scenario)


def test_collapsed_state_and_cursor_survive_a_reload(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("enter", "j")
        AddAccount(session_factory()).execute("Rent", AccountType.expense).unwrap()
        await pilot.press("r")
        assert _names(app) == ["Assets", "Assets", "Expenses", "Groceries", "Rent"]
        assert table(app, "accounts").grid.cursor_row == 2

    drive(app, scenario)


def test_filter_keeps_ancestors_and_enter_keeps_the_filter(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("slash", "s", "a", "v")
        assert _names(app) == ["Assets", "Assets", "Savings"]
        await pilot.press("enter")
        assert _names(app) == ["Assets", "Assets", "Savings"]
        assert not table(app, "accounts").busy
        await pilot.press("r")
        assert _names(app) == ["Assets", "Assets", "Savings"]  # reapplied on reload
        await pilot.press("slash", "ctrl+u", "escape")
        assert len(_names(app)) == 6

    drive(app, scenario)


def test_filter_is_case_insensitive_and_clears_on_escape(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("slash", "G", "R", "O")
        assert _names(app) == ["Expenses", "Groceries"]
        await pilot.press("escape")
        assert len(_names(app)) == 6
        assert not table(app, "accounts").busy

    drive(app, scenario)


def test_while_the_filter_is_open_the_shells_keys_are_off(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        editor = table(app, "accounts")
        await pilot.press("slash")
        assert editor.busy
        await pilot.press("1", "r", "q", "colon")
        assert editor.filter_input.value == "1rq:"
        assert app.is_running
        await pilot.press("ctrl+p")
        assert app.screen is app.shell
        await pilot.press("escape")
        assert not editor.busy
        assert editor.filter_input.value == ""
        assert not editor.filter_input.display
        assert len(_names(app)) == 6
        assert app.screen is app.shell
        await pilot.press("ctrl+p")
        assert app.screen is not app.shell

    drive(app, scenario)


def test_the_palette_offers_the_screens_and_no_theme_or_screenshot(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        titles = [c.title for c in app.get_system_commands(app.shell)]
        assert titles[:15] == [
            "Accounts", "Net worth", "Spending", "Budget", "History", "About", "Import statement", "Import trades",
            "Net worth chart", "Net worth table", "Net worth sample dates",
            "Budget chart", "Budget table", "Undo", "Redo",
        ]
        assert set(titles) == {
            "Accounts", "Net worth", "Spending", "Budget", "History", "About", "Import statement", "Import trades",
            "Net worth chart", "Net worth table", "Net worth sample dates",
            "Budget chart", "Budget table", "Undo", "Redo", "Refresh", "Keys", "Quit",
        }
        keys = next(c for c in app.get_system_commands(app.shell) if c.title == "Keys")
        keys.callback()
        await pilot.pause()
        assert isinstance(app.screen, HelpPopup)
        await pilot.press("escape")
        await pilot.press("colon")
        assert app.screen is not app.shell
        await pilot.press("escape")
        assert app.screen is app.shell

    drive(app, scenario)


def test_escape_at_the_bottom_of_the_view_stack_does_nothing(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("escape")
        assert app.is_running
        assert app.screen is app.shell

    drive(app, scenario)


def test_q_quits(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("q")

    drive(app, scenario)
    assert not app.is_running


def test_a_build_error_is_shown_instead_of_the_rows(session_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    from kohle.app.tui.views import accounts

    def broken(make_session):
        return accounts.EditPolicyBuilder.for_model(accounts.AccountRow).visible(["nope"]).build()

    monkeypatch.setattr(accounts, "accounts_table", lambda make_session: accounts.TableControllerBuilder
                        .for_model(accounts.AccountRow, key="id").edit_policy(broken(make_session)).build(make_session))
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        shown = str(app.shell.query_one("#build-error").render())
        assert "Unknown columns ['nope']" in shown
        await pilot.press("r", "j", "slash")
        assert app.is_running

    drive(app, scenario)


def test_write_refuses_on_a_reader_before_the_call_runs(session_factory) -> None:
    app = KohleApp(session_factory, Path("test.db"), DeviceIsReader(Path("config.toml")))
    calls: list[str] = []

    async def scenario(pilot) -> None:
        refused = app.write(lambda: calls.append("ran") or Result.ok(1), lambda value: "done")
        assert isinstance(refused, DeviceIsReader)
        assert calls == []
        assert status(app) == str(refused)

    drive(app, scenario)


def test_write_shows_the_message_and_reloads_the_view(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        def add():
            return AddAccount(session_factory()).execute("Rent", AccountType.expense)

        assert app.write(add, lambda account: f"Added {account.name}") is None
        assert status(app) == "Added Rent"
        assert "Rent" in _names(app)

    drive(app, scenario)


def test_write_shows_an_error_and_returns_it(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        failed = app.write(
            lambda: AddAccount(session_factory()).execute("Assets", AccountType.asset), lambda account: "never"
        )
        assert failed is not None
        assert status(app) == str(failed)

    drive(app, scenario)


def test_a_failed_reload_after_a_write_does_not_hide_the_write(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        monkeypatch.setattr(ListAccount, "execute", lambda self: Result.err(AccountError("gone")))
        assert app.write(lambda: Result.ok("x"), lambda value: "Did it") is None
        assert status(app) == "Did it — refresh failed: gone"

    drive(app, scenario)


def test_a_long_message_wraps_to_at_most_three_lines(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        app.say("word " * 200, error=True)
        await pilot.pause()
        assert app.shell.status_bar.size.height <= 3
        app.say("short")
        await pilot.pause()
        assert app.shell.status_bar.size.height == 1

    drive(app, scenario)


def _header(app: KohleApp) -> str:
    return str(app.shell.query_one("#header").render())


def test_no_tab_bar_or_footer_is_mounted(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        for widget in (TabbedContent, Tabs, TabPane, Footer):
            assert list(app.shell.query(widget)) == []

    drive(app, scenario)


def test_the_header_names_the_view_and_the_badge(session_factory) -> None:
    app = KohleApp(session_factory, Path("/ledgers/home.db"), DeviceIsReader(Path("config.toml")))

    async def scenario(pilot) -> None:
        for key, title in (("1", "Accounts"), ("2", "Net worth"), ("3", "Spending"), ("4", "Budget"), ("5", "History"), ("6", "About")):
            await pilot.press(key)
            header = _header(app)
            assert header.split()[: 1 + len(title.split())] == ["kohle", *title.split()]
            assert "/ledgers/home.db" not in header
            assert header.rstrip().endswith("READER")

    drive(app, scenario)


def test_the_palette_shows_net_worth_for_a_fuzzy_name_and_offers_no_statement(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("colon")
        await pilot.pause()
        palette = app.screen
        listed = palette.query_one(CommandList)
        await pilot.press(*"networth")
        await until(pilot, lambda: listed.option_count > 0 and "Net worth" in str(listed.get_option_at_index(0).prompt))
        assert not any("Statement" in str(listed.get_option_at_index(i).prompt) for i in range(listed.option_count))
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is app.shell
        assert app.shell._current == "net-worth"
        assert "Net worth" in _header(app)
        assert app.shell.current_view().query_one(ContentSwitcher).current == "snapshot"

    drive(app, scenario)


def test_escape_walks_the_back_stack_and_stops_at_the_first_view(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("2", "4")
        assert app.shell._current == "budget"
        await pilot.press("escape")
        assert app.shell._current == "net-worth"
        await pilot.press("escape")
        assert app.shell._current == "accounts"
        await pilot.press("escape", "escape")
        assert app.shell._current == "accounts"
        assert app.is_running

    drive(app, scenario)


@pytest.mark.parametrize("view_id", ["2", "4", "5"])
@pytest.mark.parametrize("key", ["h", "l", "left", "right"])
def test_h_and_l_do_not_switch_views(session_factory, view_id, key) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press(view_id)
        shown = app.shell._current
        await pilot.press(key)
        assert app.shell._current == shown
        assert app.shell._back == ["accounts"]

    drive(app, scenario)


def test_import_refresh_undo_redo_and_quit_keep_their_meaning(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("i")
        await pilot.pause()
        assert isinstance(app.screen, ImportDialog)
        await pilot.press("escape")
        await pilot.pause()
        AddAccount(session_factory()).execute("Rent", AccountType.expense).unwrap()
        await pilot.press("r")
        assert "Rent" in _names(app)
        await pilot.press("u")
        assert "Rent" not in _names(app)
        await pilot.press("ctrl+r")
        assert "Rent" in _names(app)
        await pilot.press("q")
        await pilot.pause()
        assert not app.is_running

    drive(app, scenario)


def test_a_date_field_shows_a_whole_date_with_the_cursor(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("f")
        await pilot.pause()
        field = app.shell.query_one("AccountsView #range-from")
        assert field.content_size.width >= len("YYYY-MM-DD") + 1

    drive(app, scenario)
