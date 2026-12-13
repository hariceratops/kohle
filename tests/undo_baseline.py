"""The undo feature's no-regression oracle: ledger and command script (issues 137, 145). Design §15.2.

`run_script` drives every ledger-opening command except `history`,
whose output the feature changes. The text it returns was captured from the
pre-feature code into `fixtures/undo_baseline.txt` before issue 137 changed any
behaviour. Do not edit the script without recapturing from pre-feature code,
which no longer exists.

cli-command-naming rewrote the command names in this script and its fixture in
place, without recapturing, so the fixture is not a fresh capture of the old code.
"""

import os
import shlex
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest
from click.testing import CliRunner
from sqlalchemy.orm import sessionmaker

from kohle.app.cli.cli import cli
from tests.pre_feature_baseline import FIXTURES, PRICE_FILE, RULES, TODAY
from tests.pre_feature_baseline import SCRIPT as LEDGER_SCRIPT

BASELINE = FIXTURES / "undo_baseline.txt"

NEST_IBAN = "DE44500105175407324931"
TRANSFER_RULES = (
    f'[[rule]]\ntransfer = "Nest"\n[rule.when]\niban = "{NEST_IBAN}"\n\n'
    '[[rule]]\nremittance = "IndianBank"\nunit = "INR"\n[rule.when]\ncounterparty = "Fernweh Transfer"\n\n'
    + RULES
)

_HEADER = (
    "AktivKonto;123 456 78;{iban};EUR\n"
    "05/01/2026 - 06/30/2026\n"
    "Old balance;;;;1000.00;EUR\n"
    "Transactions pending are not included in this report.\n"
    "Booking date;Value date;Transaction Type;Beneficiary / Originator;Payment Details;"
    "IBAN / Account Number;BIC;Customer Reference;Mandate Reference;Creditor ID;Compensation amount;"
    "Original Amount;Ultimate creditor;Number of transactions;Number of cheques;Debit;Credit;Currency\n"
)


def _row(day: str, party: str, details: str, iban: str, amount: str) -> str:
    debit, credit = (amount, "") if amount.startswith("-") else ("", amount)
    return f"{day};{day};SEPA Transfer;{party};{details};{iban};;;;;;;;;;{debit};{credit};EUR\n"


def _statement(iban: str, *rows: str) -> str:
    return _HEADER.format(iban=iban) + "".join(rows) + "Account balance;06/30/2026;;;1000.00;EUR\n"


# The second pair is further apart than the mirror window, so `kohle-cli transfer join` has
# a fall-through line to join.
_CHECKING_LATE = _statement(
    "DE89370400440532013000",
    _row("05/04/2026", "Erika Beispiel", "Move to nest", NEST_IBAN, "-200.00"),
    _row("06/02/2026", "Fernweh Transfer", "Fernweh payment", "", "-1012.00"),
    _row("06/10/2026", "Fernweh Transfer", "Fernweh refund", "", "1100.00"),
)
_NEST_LATE = _statement(
    NEST_IBAN,
    _row("05/20/2026", "Erika Beispiel", "Arrived late", "", "200.00"),
)

# Entry ids are those of the ledger the script itself builds.
TRANSFER_SCRIPT: list[list[str]] = [
    ["setting", "set", "colour", "red"],
    ["account", "add", "Nest", "--type", "asset", "--iban", NEST_IBAN],
    ["account", "add", "IndianBank", "--type", "asset"],
    ["unit", "add", "INR", "Indian rupee", "--kind", "currency"],
    ["classification-rules", "load", "@TRANSFER_RULES@", "--yes"],
    ["classification-rules", "edit"],
    ["classification-rules", "show"],
    ["import", "kohle-deutsche-bank", "Checking", "@CHECKING_APRIL@"],
    ["import", "kohle-deutsche-bank", "Nest", "@NEST_APRIL@"],
    ["import", "kohle-deutsche-bank", "Checking", "@CHECKING_LATE@"],
    ["transfer", "list-unmirrored"],
    ["import", "kohle-deutsche-bank", "Nest", "@NEST_LATE@"],
    ["ledger-entries", "list-unclassified"],
    ["transfer", "list-unmirrored"],
    ["transfer", "join", "@ARRIVED_LATE@", "@MOVE_TO_NEST@"],
    ["transfer", "list-unmirrored"],
    ["transfer", "unjoin", "@ARRIVED_LATE@"],
    ["ledger-entries", "list-unclassified"],
    ["remittance", "list-pending"],
    ["remittance", "complete", "@FERNWEH_PAYMENT@", "9000"],
    ["remittance", "uncomplete", "@FERNWEH_PAYMENT@"],
    ["remittance", "complete", "@FERNWEH_PAYMENT@", "90000"],
    ["remittance", "complete", "@FERNWEH_REFUND@", "90000"],
    ["remittance", "list-pending"],
    ["classification-rules", "run", "--yes"],
    ["classification-rules", "show"],
    ["unit", "list"],
    ["account", "list"],
    ["setting", "list"],
    ["ledger-entries", "list", "Nest", "--from", "2026-01-01", "--to", "2026-12-31"],
    ["ledger-entries", "list", "Checking", "--from", "2026-01-01", "--to", "2026-12-31"],
    ["report", "balance", "Checking"],
    ["report", "balance", "Nest"],
    ["report", "balance", "IndianBank"],
    ["report", "balance", "Unclassified Income"],
    ["report", "open-positions"],
    ["report", "realised-gains"],
    ["report", "owed"],
    ["report", "net-worth"],
    ["report", "net-worth-history", "--from", "2026-01-01"],
    ["report", "budget", "--from", "2026-01-01"],
]

SCRIPT: list[list[str]] = [args for args in LEDGER_SCRIPT if args != ["history"]] + TRANSFER_SCRIPT

ENTRY_IDS = {
    "@ARRIVED_LATE@": "30",
    "@MOVE_TO_NEST@": "27",
    "@FERNWEH_PAYMENT@": "28",
    "@FERNWEH_REFUND@": "29",
}

# Appends a catch-all category rule, so `kohle-cli classification-rules edit` has a change to apply.
_EDITOR = (
    "import sys\n"
    "with open(sys.argv[1], 'a') as f:\n"
    "    f.write('\\n[[rule]]\\naccount = \"Rent\"\\n[rule.when]\\ndescription = \"miete\"\\n')\n"
)


def run_script(session_factory: sessionmaker, after: Callable[[list[str], int], None] | None = None) -> str:
    """Run `SCRIPT` and return one block per command: the command line, the
    exit code, and the output. `after` is called with each command's arguments
    and exit code, inside the script's environment, once its block is written."""
    blocks: list[str] = []
    with pytest.MonkeyPatch.context() as mp, tempfile.TemporaryDirectory() as tmp:
        written = {
            "@RULES@": ("rules.toml", RULES),
            "@TRANSFER_RULES@": ("transfer_rules.toml", TRANSFER_RULES),
            "@CHECKING_LATE@": ("checking_late.csv", _CHECKING_LATE),
            "@NEST_LATE@": ("nest_late.csv", _NEST_LATE),
        }
        files = {
            "@BANK@": str(FIXTURES / "deutsche_bank_statement.csv"),
            "@BROKER@": str(FIXTURES / "simple_broker.csv"),
            "@CHECKING_APRIL@": str(FIXTURES / "transfer_checking.csv"),
            "@NEST_APRIL@": str(FIXTURES / "transfer_savings.csv"),
        }
        for placeholder, (name, content) in written.items():
            path = Path(tmp) / name
            path.write_text(content)
            files[placeholder] = str(path)
        prices = Path(tmp) / "prices.csv"
        prices.write_text(PRICE_FILE)
        editor = Path(tmp) / "editor.py"
        editor.write_text(_EDITOR)
        mp.setenv("VISUAL", f"{shlex.quote(sys.executable)} {shlex.quote(str(editor))}")
        mp.setenv("KOHLE_PRICE_FILE", str(prices))
        mp.setenv("XDG_CONFIG_HOME", str(Path(tmp) / "config"))
        mp.setenv("XDG_DATA_HOME", str(Path(tmp) / "data"))
        mp.setenv("KOHLE_DB", os.path.join(tmp, "unused.db"))

        class PinnedDate(TODAY.__class__):
            @classmethod
            def today(cls) -> "PinnedDate":
                return cls(TODAY.year, TODAY.month, TODAY.day)

        mp.setattr("kohle.app.cli.cli.date", PinnedDate)

        runner = CliRunner()
        for args in SCRIPT:
            args = [files.get(a, ENTRY_IDS.get(a, a)) for a in args]
            # `kohle-cli classification-rules edit` is the one command that prompts.
            result = runner.invoke(cli, args, obj=session_factory, input="y\n")
            shown = " ".join(a if not a.startswith("/") else Path(a).name for a in args)
            blocks.append(f"$ {shown}\n[exit {result.exit_code}]\n{result.output}")
            if after is not None:
                after(args, result.exit_code)
    return "\n".join(blocks)
