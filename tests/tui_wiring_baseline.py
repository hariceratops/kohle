"""Drives every CLI command this feature touches, on success and refusal paths.

Design `dev/design/tui-wiring.md` §8.4. Captured into
`tests/fixtures/tui_wiring_baseline.txt` in issue 153's second commit, from
pre-feature code and before any CLI change. Every later slice compares the
CLI's output with that file byte for byte. Do not edit this script without
recapturing from pre-feature code, which no longer exists.

`python -m tests.tui_wiring_baseline` rewrites the fixture.

cli-command-naming rewrote the command names in this script and its fixture in
place, without recapturing, so the fixture is not a fresh capture of the old code.
"""

import os
import tempfile
from datetime import date
from pathlib import Path

import pytest
from click.testing import CliRunner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from kohle.app.cli.cli import cli
from kohle.db.connection import base
from tests.pre_feature_baseline import FIXTURES, PRICE_FILE, TODAY
from tests.pre_feature_baseline import SCRIPT as LEDGER_SCRIPT

BASELINE = FIXTURES / "tui_wiring_baseline.txt"

TOUCHED = [
    ["account", "list"],
    ["account", "list", "Savings"],
    ["ledger-entries", "list", "Checking", "--from", "2026-01-01", "--to", "2026-12-31"],
    ["ledger-entries", "list", "Depot", "--from", "2026-03-01", "--to", "2026-03-31"],
    ["ledger-entries", "list", "Nobody", "--from", "2026-01-01", "--to", "2026-12-31"],
    ["ledger-entries", "list", "Checking", "--from", "yesterday", "--to", "2026-12-31"],
    ["ledger-entries", "list", "Checking", "--from", "2026-01-01", "--to", "tomorrow"],
    ["ledger-entries", "list", "Checking", "--from", "2026-12-31", "--to", "2026-01-01"],
    ["ledger-entries", "list", "Checking", "--from", "2026-03-01", "--to", "2026-03-01"],
    ["ledger-entries", "list", "Checking", "--from", "20260301", "--to", "20260101"],
    ["report", "net-worth"],
    ["report", "net-worth", "--max-age-days", "1"],
    ["report", "balance", "Checking"],
    ["report", "balance", "Depot"],
    ["report", "balance", "Nobody"],
    ["report", "open-positions"],
    ["report", "budget"],
    ["report", "budget", "--from", "2026-02-01", "--to", "2026-04-30"],
    ["report", "budget", "--to", "2027-01-01"],
    ["report", "budget", "--from", "2026-05-01", "--to", "2026-02-01"],
    ["report", "budget", "--from", "yesterday"],
    ["report", "budget", "--to", "2026-13-40"],
    ["plugin", "list"],
    ["import", "kohle-deutsche-bank", "Checking", "@BANK@"],
    ["import", "no-such-plugin", "Checking", "@BANK@"],
    ["import", "kohle-deutsche-bank", "Checking", "@GARBAGE@"],
    ["import", "kohle-deutsche-bank", "Checking", "@MISSING@"],
    ["import", "kohle-deutsche-bank", "Nobody", "@BANK@"],
    ["import", "kohle-simple-broker", "Checking", "@BROKER@"],
    ["import", "kohle-simple-broker", "Checking", "Nobody", "@BROKER@"],
    ["history"],
    ["account", "rename", "Rent", "Housing"],
    ["account", "rename", "Housing", "Housing"],
    ["account", "rename", "Nobody", "Whatever"],
    ["account", "rename", "Housing", "Groceries"],
    ["account", "set-iban", "Depot", "DE44500105175407324931"],
    ["account", "set-iban", "Depot", "DE44500105175407324931"],
    ["account", "set-iban", "Depot", "--clear"],
    ["account", "set-iban", "Depot", "--clear"],
    ["account", "set-iban", "Depot", "not-an-iban"],
    ["account", "move", "Holiday", "Depot"],
    ["account", "move", "Holiday", "Depot"],
    ["account", "move", "Holiday", "--top-level"],
    ["account", "move", "Holiday", "--top-level"],
    ["account", "move", "Savings", "Holiday"],
    ["ledger-entries", "set-description", "1", "pay day"],
    ["ledger-entries", "set-description", "1", "pay day"],
    ["ledger-entries", "set-description", "9999", "missing"],
    ["account", "list"],
    ["history"],
    ["undo"],
    ["undo", "9999"],
    ["redo"],
    ["redo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["undo"],
    ["redo"],
    ["history"],
    ["account", "list"],
    ["spending-cap", "set", "--from", "yesterday", "Groceries", "50", "day 1"],
    ["workday-calendar", "set", "--from", "yesterday", "DE-BY"],
    ["record", "2026-02-01", "bad", "twelve", "--from", "Checking", "--to", "Groceries"],
]

SCRIPT: list[list[str]] = LEDGER_SCRIPT + TOUCHED


def run_script(session_factory: sessionmaker) -> str:
    """Run `SCRIPT` and return one block per command: the command line, the
    exit code, and the output."""
    blocks: list[str] = []
    with pytest.MonkeyPatch.context() as mp, tempfile.TemporaryDirectory() as tmp:
        garbage = Path(tmp) / "garbage.csv"
        garbage.write_text("this is not a statement\n")
        files = {
            "@BANK@": str(FIXTURES / "deutsche_bank_statement.csv"),
            "@BROKER@": str(FIXTURES / "simple_broker.csv"),
            "@RULES@": str(Path(tmp) / "rules.toml"),
            "@GARBAGE@": str(garbage),
            "@MISSING@": "no-such-statement.csv",
        }
        Path(files["@RULES@"]).write_text('[[rule]]\naccount = "Groceries"\n[rule.when]\ndescription = "aldi"\n')
        prices = Path(tmp) / "prices.csv"
        prices.write_text(PRICE_FILE)
        mp.setenv("KOHLE_PRICE_FILE", str(prices))
        mp.setenv("XDG_CONFIG_HOME", str(Path(tmp) / "config"))
        mp.setenv("XDG_DATA_HOME", str(Path(tmp) / "data"))
        mp.setenv("KOHLE_DB", os.path.join(tmp, "unused.db"))

        class PinnedDate(date):
            @classmethod
            def today(cls) -> "PinnedDate":
                return cls(TODAY.year, TODAY.month, TODAY.day)

        mp.setattr("kohle.app.cli.cli.date", PinnedDate)

        runner = CliRunner()
        for args in SCRIPT:
            args = [files.get(a, a) for a in args]
            result = runner.invoke(cli, args, obj=session_factory)
            shown = " ".join(a if not a.startswith("/") else Path(a).name for a in args)
            blocks.append(f"$ {shown}\n[exit {result.exit_code}]\n{result.output}")
    return "\n".join(blocks)


def capture() -> str:
    import tests.conftest  # noqa: F401  registers the sampling-rule seed the tests build their schema with

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    base.metadata.create_all(bind=engine)
    return run_script(sessionmaker(bind=engine, expire_on_commit=False))


if __name__ == "__main__":
    BASELINE.write_text(capture())
