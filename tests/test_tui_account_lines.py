"""The Accounts right pane: the highlighted account's lines.

Issues 154, 169."""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import time_machine
from click.testing import CliRunner

from kohle.app.cli.cli import cli as kohle_cli
from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views import statement as statement_module
from kohle.app.tui.views.statement import StatementPane, default_range, signed
from kohle.domain.domain_errors import EndDatePrecedesStartDateError
from kohle.domain.models import AccountType
from kohle.use_cases.accounts import AddAccount
from kohle.use_cases.journal import StatementLine
from tests.tui_helpers import cli, drive, status, table_rows

TODAY = date(2026, 3, 30)


def _seed(session_factory) -> KohleApp:
    AddAccount(session_factory()).execute("Checking", AccountType.asset).unwrap()
    AddAccount(session_factory()).execute("Groceries", AccountType.expense).unwrap()
    for day, description, amount in (
        ("2026-02-10", "old rent", "700"),
        ("2026-03-05", "market", "12.50"),
        ("2026-03-10", "bakery", "4"),
    ):
        result = cli(["record", day, description, amount, "--from", "Checking", "--to", "Groceries"], session_factory)
        assert result.exit_code == 0, result.output
    return KohleApp(session_factory, Path("test.db"), None)


def _cli_cells(session_factory, start: str, end: str) -> list[list[str]]:
    """The CLI's rows as date, description, signed quantity, unit, for the asset account Checking."""
    output = cli(["entries-in-period", "Checking", start, end], session_factory).output
    rows = [re.split(r"\s{2,}", line.strip()) for line in output.splitlines()[2:]]
    return [[row[1], row[2], ("+" if row[4] == "dr" else "-") + row[5], row[6]] for row in rows]


def _same_cells(shown: list[list[str]], expected: list[list[str]]) -> None:
    # The CLI rounds quantities to cents; the view shows them in full.
    assert [[*r[:2], float(r[2]), r[3]] for r in shown] == [[*r[:2], float(r[2]), r[3]] for r in expected]


def pane(app: KohleApp) -> StatementPane:
    return app.shell.query_one(StatementPane)


def _range(app: KohleApp) -> tuple[str, str]:
    bar = pane(app).bar
    return bar.start_input.value, bar.end_input.value


def test_the_right_pane_matches_entries_in_period(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        shown = table_rows(app, "accounts", 1)
        assert [row[:2] for row in shown] == [["2026-03-05", "market"], ["2026-03-10", "bakery"]]
        _same_cells(shown, _cli_cells(session_factory, "2026-03-01", "2026-03-30"))
        assert str(pane(app).heading.content) == "Checking"

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_default_range_is_the_thirty_days_ending_today() -> None:
    assert default_range(date(2026, 3, 30)) == (date(2026, 3, 1), date(2026, 3, 30))
    # The 1st of January is still a valid, non-empty range.
    assert default_range(date(2026, 1, 1)) == (date(2025, 12, 3), date(2026, 1, 1))


def test_bracket_keys_shift_the_range(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("left_square_bracket")
        await pilot.pause()
        assert _range(app) == ("2026-01-30", "2026-02-28")
        _same_cells(table_rows(app, "accounts", 1), _cli_cells(session_factory, "2026-01-30", "2026-02-28"))
        await pilot.press("right_square_bracket", "right_square_bracket")
        await pilot.pause()
        assert _range(app) == ("2026-03-31", "2026-04-29")
        assert table_rows(app, "accounts", 1) == []

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_brackets_step_from_the_applied_range_not_typed_text(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        pane(app).bar.start_input.value = "1999-01-01"
        await pilot.press("right_square_bracket")
        await pilot.pause()
        assert _range(app) == ("2026-03-31", "2026-04-29")

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_a_typed_range_is_applied_with_enter(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("f")
        bar = pane(app).bar
        assert app.focused is bar.start_input
        bar.start_input.value = "2026-02-01"
        bar.end_input.value = "2026-02-28"
        await pilot.press("enter")
        await pilot.pause()
        assert [row[:2] for row in table_rows(app, "accounts", 1)] == [["2026-02-10", "old rent"]]
        assert app.focused is not bar.start_input

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_escape_in_a_range_field_restores_the_applied_range(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("f")
        bar = pane(app).bar
        bar.start_input.value = "2026-02-01"
        await pilot.press("escape")
        await pilot.pause()
        assert _range(app) == ("2026-03-01", "2026-03-30")
        assert app.shell._current == "accounts"

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_invalid_date_shows_a_message(session_factory, monkeypatch) -> None:
    app = _seed(session_factory)
    queries: list[object] = []
    real = statement_module.QueryAccountStatement

    def counting(session):
        queries.append(session)
        return real(session)

    monkeypatch.setattr(statement_module, "QueryAccountStatement", counting)

    async def scenario(pilot) -> None:
        await pilot.pause()
        before = table_rows(app, "accounts", 1)
        queried = len(queries)
        await pilot.press("f")
        pane(app).bar.start_input.value = "2026-13-01"
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "from: '2026-13-01' is not a date YYYY-MM-DD"
        assert len(queries) == queried
        assert table_rows(app, "accounts", 1) == before
        pane(app).bar.start_input.value = "2026-03-01"
        pane(app).bar.end_input.value = "soon"
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "to: 'soon' is not a date YYYY-MM-DD"
        assert len(queries) == queried
        assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_a_reversed_range_shows_the_clis_message(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        kept = table_rows(app, "accounts", 1)
        assert kept
        await pilot.press("f")
        bar = pane(app).bar
        bar.start_input.value = "2026-03-30"
        bar.end_input.focus()
        bar.end_input.value = "2026-03-01"
        await pilot.press("enter")
        await pilot.pause()
        refused = cli(["entries-in-period", "Checking", "2026-03-30", "2026-03-01"], session_factory)
        assert refused.output == f"Error: {status(app)}\n"
        assert status(app) == str(EndDatePrecedesStartDateError("2026-03-30", "2026-03-01"))
        assert table_rows(app, "accounts", 1) == kept
        assert bar.end_input.has_class("-refused")

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_a_rename_shows_in_the_heading_after_refresh(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        result = CliRunner().invoke(kohle_cli, ["rename-account", "Checking", "Current"], obj=session_factory)
        assert result.exit_code == 0, result.output
        await pilot.press("r")
        await pilot.pause()
        assert str(pane(app).heading.content) == "Current"
        assert len(table_rows(app, "accounts", 1)) == 2

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def _line(is_debit: bool) -> StatementLine:
    return StatementLine(1, 1, date(2026, 3, 5), "x", None, is_debit, Decimal(5), "EUR", Decimal(5), None)


@pytest.mark.parametrize(
    ("account_type", "is_debit", "sign"),
    [
        (AccountType.asset, True, 1),
        (AccountType.asset, False, -1),
        (AccountType.expense, True, 1),
        (AccountType.expense, False, -1),
        (AccountType.liability, False, 1),
        (AccountType.liability, True, -1),
        (AccountType.income, False, 1),
        (AccountType.income, True, -1),
    ],
)
def test_a_line_is_signed_by_what_it_does_to_the_balance(account_type, is_debit, sign) -> None:
    assert signed(_line(is_debit), account_type).quantity == 5 * sign


def test_the_classify_prefixes_are_dropped_from_display_only(session_factory) -> None:
    app = _seed(session_factory)
    for day, description in (("2026-03-11", "Classify: rewe"), ("2026-03-12", "Reclassify: aldi")):
        result = cli(["record", day, description, "3", "--from", "Checking", "--to", "Groceries"], session_factory)
        assert result.exit_code == 0, result.output

    async def scenario(pilot) -> None:
        await pilot.pause()
        assert [r[1] for r in table_rows(app, "accounts", 1)][-2:] == ["rewe", "aldi"]
        stored = cli(["entries-in-period", "Checking", "2026-03-01", "2026-03-30"], session_factory).output
        assert "Classify: rewe" in stored
        assert "Reclassify: aldi" in stored

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_pane_shows_the_opening_balance_top_right_and_the_closing_bottom_right(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        opening, closing = pane(app).opening, pane(app).closing
        assert str(opening.content) == "Opening -700.00 EUR"
        assert str(closing.content) == "Closing -716.50 EUR"
        assert opening.region.right == pane(app).region.right
        assert closing.region.bottom == pane(app).region.bottom
        assert opening.region.y == pane(app).heading.region.y

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_balances_move_with_the_range_and_clear_with_no_account(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("right_square_bracket")
        await pilot.pause()
        assert str(pane(app).opening.content) == "Opening -716.50 EUR"
        pane(app).show_account(None)
        assert str(pane(app).opening.content) == ""
        assert str(pane(app).closing.content) == ""

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)
