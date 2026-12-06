"""`kohle/app/importing.py`, shared by both frontends.

Design §8.2, issue 157."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from kohle.app.importing import import_statement_file
from kohle.core.result import Result
from kohle.domain.domain_errors import UnknownImporterPlugin
from kohle.domain.models import AccountType, JournalEntry
from kohle.plugin.importer_plugin import (
    CashRow,
    ImportError,
    StatementImporterPlugin,
    StatementRow,
)
from kohle.use_cases.accounts import AddAccount


class _Unreadable(ImportError):
    def __str__(self) -> str:
        return "cannot make sense of this file"


class _FakePlugin(StatementImporterPlugin):
    def __init__(self, rows: list[StatementRow] | None) -> None:
        self.rows = rows
        self.paths: list[str] = []

    @property
    def name(self) -> str:
        return "fake"

    def import_statement(self, statement_path: str) -> Result[list[StatementRow], ImportError]:
        self.paths.append(statement_path)
        if self.rows is None:
            return Result.err(_Unreadable())
        return Result.ok(self.rows)


def _cash(reference: str) -> CashRow:
    return CashRow(
        entry_date=date(2026, 3, 3),
        reference=reference,
        description="Gift",
        amount=Decimal(5),
        counterparty_name=None,
        counterparty_iban=None,
    )


def _entries(session_factory) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(JournalEntry))


def _sessions(session_factory):
    made: list[object] = []

    def make():
        made.append(object())
        return session_factory()

    return make, made


def test_unknown_plugin_is_refused(session_factory) -> None:
    make, made = _sessions(session_factory)

    res = import_statement_file(make, {"fake": _FakePlugin([])}, "other", "f.csv", "Cash", None)

    assert isinstance(res.unwrap_err(), UnknownImporterPlugin)
    assert str(res.unwrap_err()) == "Plugin not found"
    assert made == []


def test_plugin_error_makes_no_session(session_factory) -> None:
    make, made = _sessions(session_factory)

    res = import_statement_file(make, {"fake": _FakePlugin(None)}, "fake", "f.csv", "Cash", None)

    assert str(res.unwrap_err()) == "cannot make sense of this file"
    assert made == []


def test_success_through_a_fake_plugin(session_factory) -> None:
    AddAccount(session_factory()).execute("Cash", AccountType.asset).unwrap()
    plugin = _FakePlugin([_cash("C-1"), _cash("C-2")])

    res = import_statement_file(session_factory, {"fake": plugin}, "fake", "f.csv", "Cash", None)

    assert res.unwrap() == 2
    assert plugin.paths == ["f.csv"]
    assert _entries(session_factory) == 2


def test_a_use_case_error_is_returned_and_writes_nothing(session_factory) -> None:
    res = import_statement_file(session_factory, {"fake": _FakePlugin([_cash("C-1")])}, "fake", "f.csv", "Nobody", None)

    assert res.is_err
    assert _entries(session_factory) == 0


@pytest.mark.parametrize("name", ["", "fake "])
def test_plugin_names_are_matched_exactly(session_factory, name: str) -> None:
    res = import_statement_file(session_factory, {"fake": _FakePlugin([])}, name, "f.csv", "Cash", None)

    assert isinstance(res.unwrap_err(), UnknownImporterPlugin)
