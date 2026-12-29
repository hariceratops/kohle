"""The import's payday line (issue 191). Design §8, §13."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from click.testing import CliRunner
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from kohle.app.cli.cli import cli
from kohle.app.importing import import_statement_file
from kohle.app.texts import import_done_text
from kohle.core.result import Result
from kohle.domain.models import JournalEntry
from kohle.plugin.importer_plugin import CashRow, StatementImporterPlugin
from kohle.use_cases.operations import Undo

RULE = "last workday"  # 2026-11-30, 12-30, 2027-01-29 under DE-BY
RULES_FILE = '[[rule]]\naccount = "Salary"\n[rule.when]\nany_field = "SALARY"\n'


def _salary(on: str, reference: str, amount: int = 2600, description: str = "SALARY") -> CashRow:
    return CashRow(
        entry_date=date.fromisoformat(on),
        reference=reference,
        description=description,
        amount=Decimal(amount),
        counterparty_name="Employer",
        counterparty_iban=None,
    )


class _Setup:
    def __init__(self, sf: sessionmaker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.sf = sf
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self._batches = 0

    def cli(self, *argv: str):
        return CliRunner().invoke(cli, list(argv), obj=self.sf)

    def ok(self, *argv: str) -> str:
        result = self.cli(*argv)
        assert result.exit_code == 0, result.output
        return result.output

    def import_rows(self, *rows: CashRow, same_file: bool = False):
        class _Plugin(StatementImporterPlugin):
            name = "fake"

            def import_statement(self, statement_path: str):
                return Result.ok(list(rows))

        self.monkeypatch.setattr("kohle.app.cli.cli.load_plugins", lambda: {"fake": _Plugin()})
        statement = self.tmp_path / f"statement-{0 if same_file else self._batches}.csv"
        statement.write_text("")
        self._batches += 1
        return self.cli("import", "fake", "Checking", str(statement))

    def entry_count(self) -> int:
        with self.sf() as session:
            return session.scalar(select(func.count()).select_from(JournalEntry))


@pytest.fixture
def ledger(session_factory: sessionmaker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pin_today) -> _Setup:
    pin_today(date(2027, 2, 1))
    setup = _Setup(session_factory, tmp_path, monkeypatch)
    for args in (
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Checking", "--type", "asset"],
        ["account", "add", "Salary", "--type", "income"],
        ["account", "add", "Bonus", "--type", "income"],
        ["workday-calendar", "set", "--from", "start", "DE-BY"],
    ):
        setup.ok(*args)
    rules = tmp_path / "rules.toml"
    rules.write_text(RULES_FILE)
    setup.ok("classification-rules", "load", str(rules), "--yes")
    return setup


def _with_payday(ledger: _Setup) -> _Setup:
    ledger.ok("payday", "set", "--from", "start", RULE, "--account", "Salary")
    return ledger


def _payday_lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if line.startswith("Payday ")]


def test_one_credit_prints_one_line_after_the_import_line(ledger: _Setup) -> None:
    _with_payday(ledger)

    result = ledger.import_rows(_salary("2027-01-28", "S1"))

    assert result.exit_code == 0, result.output
    assert result.output == (
        "Import succeeded, 1 entries imported\n"
        "Payday 2027-01-28 (Salary): period 2026-12-30 – 2027-01-27 closed\n"
    )


def test_two_credits_print_two_lines_ascending(ledger: _Setup) -> None:
    _with_payday(ledger)

    result = ledger.import_rows(_salary("2026-12-22", "S2"), _salary("2026-11-27", "S1"))

    assert result.exit_code == 0, result.output
    assert _payday_lines(result.output) == [
        "Payday 2026-11-27 (Salary): period 2026-10-30 – 2026-11-26 closed",
        "Payday 2026-12-22 (Salary): period 2026-11-27 – 2026-12-21 closed",
    ]


def test_a_reimport_prints_no_line(ledger: _Setup) -> None:
    _with_payday(ledger)
    ledger.import_rows(_salary("2027-01-28", "S1"), same_file=True)

    result = ledger.import_rows(_salary("2027-01-28", "S1"), same_file=True)

    assert result.exit_code == 0, result.output
    assert result.output == "Import succeeded, 0 entries imported\n"


def test_no_account_set_prints_what_an_import_with_no_payday_entry_prints(ledger: _Setup) -> None:
    rows = (_salary("2027-01-28", "S1"),)
    without_entry = ledger.import_rows(*rows).output
    ledger.ok("undo")
    ledger.ok("payday", "set", "--from", "start", RULE)

    result = ledger.import_rows(*rows)

    assert result.exit_code == 0, result.output
    assert result.output == without_entry == "Import succeeded, 1 entries imported\n"


def test_a_credit_into_unclassified_income_prints_no_line_nor_does_the_later_reclassify(ledger: _Setup) -> None:
    _with_payday(ledger)

    result = ledger.import_rows(_salary("2027-01-28", "S1", description="UNMATCHED"))

    assert result.output == "Import succeeded, 1 entries imported\n"
    assert "2027-01-28" not in ledger.ok("payday", "dates", "--from", "2027-01-01", "--to", "2027-01-29").split("forecast")[0]
    with ledger.sf() as session:
        entry_id = session.scalar(select(JournalEntry.id))
    reclassified = ledger.ok("ledger-entries", "reclassify", str(entry_id), "Salary")
    assert _payday_lines(reclassified) == []
    assert "2027-01-28  observed" in ledger.ok("payday", "dates", "--from", "2027-01-01", "--to", "2027-01-29")


def test_classification_rules_run_prints_no_payday_line(ledger: _Setup) -> None:
    _with_payday(ledger)
    ledger.import_rows(_salary("2027-01-28", "S1", description="UNMATCHED"))
    rules = ledger.tmp_path / "later.toml"
    rules.write_text('[[rule]]\naccount = "Salary"\n[rule.when]\nany_field = "UNMATCHED"\n')
    ledger.ok("classification-rules", "load", str(rules), "--yes")

    output = ledger.ok("classification-rules", "run", "--yes")

    assert _payday_lines(output) == []
    assert "2027-01-28  observed" in ledger.ok("payday", "dates", "--from", "2027-01-01", "--to", "2027-01-29")


def test_a_credit_on_an_already_observed_date_prints_no_line(ledger: _Setup) -> None:
    _with_payday(ledger)
    ledger.import_rows(_salary("2027-01-28", "S1"))

    result = ledger.import_rows(_salary("2027-01-28", "S2", amount=300))

    assert result.output == "Import succeeded, 1 entries imported\n"


def test_no_start_entry_prints_no_line_and_exits_zero(ledger: _Setup) -> None:
    ledger.ok("payday", "set", "--from", "2026-12-01", RULE, "--account", "Salary")

    result = ledger.import_rows(_salary("2027-01-28", "S1"))

    assert result.exit_code == 0, result.output
    assert result.output == "Import succeeded, 1 entries imported\n"
    assert ledger.entry_count() == 1


def test_a_missing_calendar_leaves_the_line_out_and_exits_zero(
    session_factory: sessionmaker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = _Setup(session_factory, tmp_path, monkeypatch)
    for args in (
        ["account", "add", "Checking", "--type", "asset"],
        ["account", "add", "Salary", "--type", "income"],
        ["payday", "set", "--from", "start", RULE, "--account", "Salary"],
    ):
        setup.ok(*args)
    rules = tmp_path / "rules.toml"
    rules.write_text(RULES_FILE)
    setup.ok("classification-rules", "load", str(rules), "--yes")

    result = setup.import_rows(_salary("2027-01-28", "S1"))

    assert result.exit_code == 0, result.output
    assert result.output == "Import succeeded, 1 entries imported\n"


def test_undoing_the_import_moves_the_paydays_and_prints_nothing_extra(ledger: _Setup) -> None:
    _with_payday(ledger)
    ledger.import_rows(_salary("2026-12-22", "S1"))
    assert "2026-12-22  observed" in ledger.ok("payday", "dates", "--from", "2026-12-01", "--to", "2027-01-29")

    undone = Undo(ledger.sf()).execute().unwrap()

    assert undone is not None
    dates = ledger.ok("payday", "dates", "--from", "2026-12-01", "--to", "2027-01-29")
    assert "2026-12-22" not in dates
    assert "2026-12-30  rule" in dates


def test_a_closed_period_is_not_locked(ledger: _Setup) -> None:
    _with_payday(ledger)
    ledger.import_rows(_salary("2027-01-28", "S1"))

    late = ledger.import_rows(_salary("2027-01-05", "S0"))

    assert late.exit_code == 0, late.output
    assert _payday_lines(late.output) == ["Payday 2027-01-05 (Salary): period 2026-11-30 – 2027-01-04 closed"]


def test_the_tui_import_shows_no_payday_line(ledger: _Setup) -> None:
    _with_payday(ledger)
    statement = ledger.tmp_path / "tui.csv"
    statement.write_text("")

    class _Plugin(StatementImporterPlugin):
        name = "fake"

        def import_statement(self, statement_path: str):
            return Result.ok([_salary("2027-01-28", "S1")])

    res = import_statement_file(lambda: ledger.sf(), {"fake": _Plugin()}, "fake", str(statement), "Checking", None)

    assert import_done_text(res.unwrap()) == "Import succeeded, 1 entries imported"
