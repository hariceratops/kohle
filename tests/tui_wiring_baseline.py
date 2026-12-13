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
    ["entries-in-period", "Checking", "2026-01-01", "2026-12-31"],
    ["entries-in-period", "Depot", "2026-03-01", "2026-03-31"],
    ["entries-in-period", "Nobody", "2026-01-01", "2026-12-31"],
    ["entries-in-period", "Checking", "yesterday", "2026-12-31"],
    ["entries-in-period", "Checking", "2026-01-01", "tomorrow"],
    ["entries-in-period", "Checking", "2026-12-31", "2026-01-01"],
    ["entries-in-period", "Checking", "2026-03-01", "2026-03-01"],
    ["entries-in-period", "Checking", "20260301", "20260101"],
    ["net-worth"],
    ["net-worth", "--max-age-days", "1"],
    ["balance", "Checking"],
    ["balance", "Depot"],
    ["balance", "Nobody"],
    ["positions"],
    ["budget"],
    ["budget", "--from", "2026-02-01", "--to", "2026-04-30"],
    ["budget", "--to", "2027-01-01"],
    ["budget", "--from", "2026-05-01", "--to", "2026-02-01"],
    ["budget", "--from", "yesterday"],
    ["budget", "--to", "2026-13-40"],
    ["plugin", "list"],
    ["import-statement", "kohle-deutsche-bank", "Checking", "@BANK@"],
    ["import-statement", "no-such-plugin", "Checking", "@BANK@"],
    ["import-statement", "kohle-deutsche-bank", "Checking", "@GARBAGE@"],
    ["import-statement", "kohle-deutsche-bank", "Checking", "@MISSING@"],
    ["import-statement", "kohle-deutsche-bank", "Nobody", "@BANK@"],
    ["import-statement", "kohle-simple-broker", "Checking", "@BROKER@"],
    ["import-statement", "kohle-simple-broker", "Checking", "Nobody", "@BROKER@"],
    ["list-operations"],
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
    ["set-entry-description", "1", "pay day"],
    ["set-entry-description", "1", "pay day"],
    ["set-entry-description", "9999", "missing"],
    ["account", "list"],
    ["list-operations"],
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
    ["list-operations"],
    ["account", "list"],
    ["set-cap", "--from", "yesterday", "Groceries", "50", "day 1"],
    ["move-state", "--from", "yesterday", "BY"],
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
