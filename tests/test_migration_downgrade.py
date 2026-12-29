"""Migration round-trip tests against a real file database.

These drive Alembic itself rather than `base.metadata.create_all`, because the
thing under test is the migration script — the one piece of the schema that
`create_all` never executes. The downgrade path had no test at all until a
review found it broken in two ways at once.
"""

import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from click.testing import CliRunner
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from kohle.app.cli.cli import cli
from kohle.db.connection import make_engine, make_session_factory
from kohle.db.schema import alembic_config
from kohle.domain.models import START, CalendarEntry
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.use_cases.operations import Redo, Undo
from kohle.use_cases.sampling import Role, current_sampling_rules

# The revision each migration under test replaced. Downgrading *to* one is what
# undoes the migration above it, and unlike "-1" it keeps meaning that as newer
# revisions land on top of head.
BEFORE_MULTI_UNIT = "62313518700b"
BEFORE_COUNTERPARTY = "7f3c1d9a2b40"
BEFORE_RULES = "a1d7c4e9b208"
BEFORE_CLASSIFICATIONS = "c5b8e2f47a13"
# TODO: set to the revision each expense-splitting migration replaces, once written
# (design §10: three migrations, one per schema-bearing slice — 018, 019, 021).
BEFORE_PEOPLE_ROOT = "3e7b91c0af52"
BEFORE_SPLITS = "TODO"
BEFORE_SPLIT_GROUPS = "TODO"
BEFORE_PRICE_BINDINGS = "a1cebfe54f33"
BEFORE_PRICES_UNIQUE_PER_DAY = "b3f9d2a41c70"
BEFORE_SETTINGS = "d4e7a8c15b92"
BEFORE_SAMPLING_RULES = "e5a1c3b7d902"
BEFORE_STATE_ENTRIES = "f6b2d4c8e013"
BEFORE_CAP_ENTRIES = "a7c3e9d5b124"
BEFORE_RULE_CONDITIONS = "b8d4f0a6c235"
BEFORE_CALENDAR_CODES = "e6c1b8d4a357"
BEFORE_PAYDAY_ENTRIES = "b4d7a2c9e156"


@pytest.fixture
def migrated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Config, Path]]:
    db = tmp_path / "kohle.db"
    db.touch()
    monkeypatch.setenv("KOHLE_DB", str(db))
    config = alembic_config()
    command.upgrade(config, "head")
    # Head is the end of the chain, but most tests here walk back down it: undo
    # what 186 added (the converted payday entry and the stripped salary item),
    # so that older downgrades see the ledger they were written for.
    _exec(
        db,
        "DELETE FROM payday_entries",
        f"UPDATE sampling_rule_lists SET rules = '{_DEFAULT_RULES}'",
    )
    yield config, db


def _exec(db: Path, *statements: str) -> None:
    conn = sqlite3.connect(db)
    for statement in statements:
        conn.execute(statement)
    conn.commit()
    conn.close()


def _tables(db: Path) -> set[str]:
    conn = sqlite3.connect(db)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    return names


def test_upgrade_creates_the_ledger_tables(migrated_db) -> None:
    _, db = migrated_db
    assert {"accounts", "units", "journal_entries", "journal_lines", "prices"} <= _tables(db)
    assert "transactions" not in _tables(db)
    assert "debit_categories" not in _tables(db)


def test_downgrade_round_trips_when_every_account_fits_the_old_schema(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        # id 2, not 1: the People root migration seeds id 1 on every migrated_db.
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Checking', 'asset', 'DE1', NULL, '2026-01-01')",
    )

    command.downgrade(config, BEFORE_MULTI_UNIT)
    assert "transactions" in _tables(db)
    assert "journal_lines" not in _tables(db)

    command.upgrade(config, "head")
    conn = sqlite3.connect(db)
    # Re-upgrading past the People-root migration re-seeds it, so "Checking"
    # is no longer the only account.
    assert conn.execute(
        "SELECT name, iban FROM accounts WHERE name = 'Checking'"
    ).fetchall() == [("Checking", "DE1")]
    conn.close()


def test_downgrade_refuses_when_an_account_has_no_iban(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Groceries', 'expense', NULL, NULL, '2026-01-01')",
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (3, 'Rent', 'expense', NULL, NULL, '2026-01-01')",
    )

    # Two IBAN-less accounts is what used to collapse to a duplicate '' and
    # kill the migration part-way through.
    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_MULTI_UNIT)
    assert "no IBAN" in str(exc_info.value)
    assert "journal_lines" in _tables(db), "refusal must leave the schema untouched"


def test_downgrade_refuses_rather_than_dropping_child_accounts(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Cash', 'asset', 'DE1', NULL, '2026-01-01')",
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (3, 'Groceries', 'asset', 'DE2', 2, '2026-01-01')",
    )

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_MULTI_UNIT)
    assert "parent" in str(exc_info.value)
    assert "journal_lines" in _tables(db)


def test_downgrade_refuses_rather_than_dropping_journal_entries(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Checking', 'asset', 'DE1', NULL, '2026-01-01')",
        "INSERT INTO units (id, kind, identifier, name, created_at) "
        "VALUES (1, 'currency', 'EUR', 'Euro', '2026-01-01')",
        "INSERT INTO journal_entries (id, entry_date, reference, description, created_at) "
        "VALUES (1, '2026-03-01', 'ref-1', 'Aldi', '2026-01-01')",
    )

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_MULTI_UNIT)
    assert "journal entrie" in str(exc_info.value)


def _seed_entry(db: Path, entry_values: str) -> None:
    _exec(
        db,
        # id 2, not 1: the People root migration seeds id 1 on every migrated_db.
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Checking', 'asset', 'DE1', NULL, '2026-01-01')",
        "INSERT INTO units (id, kind, identifier, name, created_at) "
        "VALUES (1, 'currency', 'EUR', 'Euro', '2026-01-01')",
        "INSERT INTO journal_entries "
        "(id, entry_date, reference, description, counterparty_name, counterparty_iban, created_at) "
        "VALUES " + entry_values,
    )


def test_counterparty_columns_round_trip_when_no_entry_carries_one(migrated_db) -> None:
    config, db = migrated_db
    _seed_entry(db, "(1, '2026-03-01', 'ref-1', 'Aldi', NULL, NULL, '2026-01-01')")

    command.downgrade(config, BEFORE_COUNTERPARTY)
    conn = sqlite3.connect(db)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(journal_entries)")}
    conn.close()
    assert "counterparty_name" not in columns
    assert "counterparty_iban" not in columns

    command.upgrade(config, "head")
    conn = sqlite3.connect(db)
    assert conn.execute(
        "SELECT description, counterparty_name FROM journal_entries"
    ).fetchall() == [("Aldi", None)]
    conn.close()


def test_downgrade_refuses_rather_than_dropping_a_counterparty(migrated_db) -> None:
    config, db = migrated_db
    _seed_entry(db, "(1, '2026-03-01', 'ref-1', 'Aldi', 'ALDI SUED', NULL, '2026-01-01')")

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_COUNTERPARTY)
    assert "counterparty" in str(exc_info.value)
    conn = sqlite3.connect(db)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(journal_entries)")}
    conn.close()
    assert "counterparty_name" in columns, "refusal must leave the schema untouched"


def test_downgrade_refuses_rather_than_dropping_non_eur_units(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO units (id, kind, identifier, name, created_at) "
        "VALUES (1, 'security', 'IE00B4L5Y983', 'Core MSCI World', '2026-01-01')",
    )

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_MULTI_UNIT)
    assert "non-EUR unit" in str(exc_info.value)


def test_rules_table_round_trips_when_no_rule_exists(migrated_db) -> None:
    config, db = migrated_db
    assert "rules" in _tables(db)

    command.downgrade(config, BEFORE_RULES)
    assert "rules" not in _tables(db)

    command.upgrade(config, "head")
    assert "rules" in _tables(db)


def test_downgrade_refuses_rather_than_dropping_the_rule_set(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Groceries', 'expense', NULL, NULL, '2026-01-01')",
        "INSERT INTO rules (id, condition, account_id, priority, created_at) "
        "VALUES (1, '{ any_field = \"REWE\" }', 2, 100, '2026-01-01')",
    )

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_RULES)
    assert "classification rule" in str(exc_info.value)
    assert "rules" in _tables(db), "refusal must leave the schema untouched"


def test_classifications_table_round_trips_when_nothing_is_classified(migrated_db) -> None:
    config, db = migrated_db
    assert "classifications" in _tables(db)

    command.downgrade(config, BEFORE_CLASSIFICATIONS)
    assert "classifications" not in _tables(db)

    command.upgrade(config, "head")
    assert "classifications" in _tables(db)


def test_downgrade_refuses_rather_than_dropping_classifications(migrated_db) -> None:
    config, db = migrated_db
    _seed_entry(db, "(1, '2026-03-01', 'ref-1', 'Aldi', 'ALDI SUED', NULL, '2026-01-01')")
    _exec(
        db,
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (3, 'Groceries', 'expense', NULL, NULL, '2026-01-01')",
        "INSERT INTO rules (id, condition, account_id, priority, created_at) "
        "VALUES (1, '{ any_field = \"ALDI\" }', 3, 100, '2026-01-01')",
        "INSERT INTO classifications "
        "(id, journal_entry_id, proposed_account_id, matched_rule_id, final_account_id, "
        "corrected, created_at) "
        "VALUES (1, 1, 3, 1, 3, 0, '2026-01-01')",
    )

    # This is the labelled data the whole feature exists to accumulate, and the
    # ledger cannot reconstruct it, so the downgrade refuses rather than drops.
    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_CLASSIFICATIONS)
    assert "classification record" in str(exc_info.value)
    assert "classifications" in _tables(db), "refusal must leave the schema untouched"


def test_upgrade_seeds_the_people_root(migrated_db) -> None:
    _, db = migrated_db
    conn = sqlite3.connect(db)
    rows = conn.execute(
        "SELECT name, type, parent_id FROM accounts WHERE name = 'People'"
    ).fetchall()
    conn.close()
    assert rows == [("People", "asset", None)]


def test_people_root_round_trips_when_the_branch_is_empty(migrated_db) -> None:
    config, db = migrated_db
    assert "People" in {r[0] for r in sqlite3.connect(db).execute("SELECT name FROM accounts")}

    command.downgrade(config, BEFORE_PEOPLE_ROOT)
    conn = sqlite3.connect(db)
    names = {r[0] for r in conn.execute("SELECT name FROM accounts")}
    conn.close()
    assert "People" not in names

    command.upgrade(config, "head")
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT name, type, parent_id FROM accounts WHERE name = 'People'").fetchall()
    conn.close()
    assert rows == [("People", "asset", None)]


def test_downgrade_refuses_rather_than_orphaning_a_person_account(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO accounts (name, type, iban, parent_id, created_at) "
        "VALUES ('Alice', 'asset', NULL, (SELECT id FROM accounts WHERE name = 'People'), '2026-01-01')",
    )

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_PEOPLE_ROOT)
    assert "1 child" in str(exc_info.value)
    assert "People" in {r[0] for r in sqlite3.connect(db).execute("SELECT name FROM accounts")}, (
        "refusal must leave the schema untouched"
    )


def test_downgrade_refuses_rather_than_dropping_lines_on_a_person_account(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO accounts (name, type, iban, parent_id, created_at) "
        "VALUES ('Alice', 'asset', NULL, (SELECT id FROM accounts WHERE name = 'People'), '2026-01-01')",
        "INSERT INTO units (id, kind, identifier, name, created_at) "
        "VALUES (1, 'currency', 'EUR', 'Euro', '2026-01-01')",
        "INSERT INTO journal_entries (id, entry_date, reference, description, created_at) "
        "VALUES (1, '2026-03-01', 'ref-1', 'Dinner', '2026-01-01')",
        "INSERT INTO journal_lines "
        "(entry_id, account_id, unit_id, quantity, unit_price, is_debit, created_at) "
        "VALUES (1, (SELECT id FROM accounts WHERE name = 'Alice'), 1, 48, 1, 1, '2026-01-01')",
    )

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_PEOPLE_ROOT)
    assert "People" in str(exc_info.value)
    assert "People" in {r[0] for r in sqlite3.connect(db).execute("SELECT name FROM accounts")}, (
        "refusal must leave the schema untouched"
    )


def test_upgrade_refuses_on_a_pre_existing_people_account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = tmp_path / "kohle.db"
    db.touch()
    monkeypatch.setenv("KOHLE_DB", str(db))
    config = alembic_config()
    command.upgrade(config, BEFORE_PEOPLE_ROOT)
    _exec(
        db,
        "INSERT INTO accounts (name, type, iban, parent_id, created_at) "
        "VALUES ('People', 'expense', NULL, NULL, '2026-01-01')",
    )

    with pytest.raises(RuntimeError) as exc_info:
        command.upgrade(config, "head")
    assert "People" in str(exc_info.value)


def test_price_bindings_round_trips_when_empty(migrated_db) -> None:
    config, db = migrated_db
    assert "price_bindings" in _tables(db)

    command.downgrade(config, BEFORE_PRICE_BINDINGS)
    assert "price_bindings" not in _tables(db)

    command.upgrade(config, "head")
    assert "price_bindings" in _tables(db)


def test_downgrade_refuses_rather_than_dropping_a_price_binding(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO units (id, kind, identifier, name, created_at) "
        "VALUES (900, 'security', 'X1', 'X', '2026-01-01')",
        "INSERT INTO price_bindings (unit_id, plugin_name, symbol) VALUES (900, 'file', 'XYZ')",
    )

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_PRICE_BINDINGS)
    assert "1 price binding" in str(exc_info.value)
    assert "price_bindings" in _tables(db), "refusal must leave the schema untouched"


def _insert_price(db: Path, day: str, source: str) -> None:
    _exec(
        db,
        f"INSERT INTO prices (unit_id, price_date, price, source) VALUES (901, '{day}', 10, '{source}')",
    )


def test_prices_are_unique_per_unit_and_day_whatever_the_source(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO units (id, kind, identifier, name, created_at) "
        "VALUES (901, 'security', 'X2', 'X', '2026-01-01')",
    )
    _insert_price(db, "2026-03-02", "file")

    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed"):
        _insert_price(db, "2026-03-02", "alphavantage")

    command.downgrade(config, BEFORE_PRICES_UNIQUE_PER_DAY)
    _insert_price(db, "2026-03-02", "alphavantage")

    _exec(db, "DELETE FROM prices WHERE source = 'alphavantage'")
    command.upgrade(config, "head")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed"):
        _insert_price(db, "2026-03-02", "alphavantage")


def test_settings_round_trips_when_empty(migrated_db) -> None:
    config, db = migrated_db
    assert "settings" in _tables(db)
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM settings").fetchone() == (0,)
    conn.close()

    command.downgrade(config, BEFORE_SETTINGS)
    assert "settings" not in _tables(db)

    command.upgrade(config, "head")
    assert "settings" in _tables(db)


def test_downgrade_refuses_rather_than_dropping_a_setting(migrated_db) -> None:
    config, db = migrated_db
    _exec(db, "INSERT INTO settings (key, value) VALUES ('state', 'BW')")

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_SETTINGS)
    assert "1 setting" in str(exc_info.value)
    assert "settings" in _tables(db), "refusal must leave the schema untouched"


_DEFAULT_RULES = "mid-month: day 15; salary: last workday"


def _rule_lists(db: Path) -> list[tuple[str]]:
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT rules FROM sampling_rule_lists ORDER BY id").fetchall()
    conn.close()
    return rows


def test_sampling_rule_lists_upgrade_seeds_the_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = tmp_path / "kohle.db"
    db.touch()
    monkeypatch.setenv("KOHLE_DB", str(db))
    command.upgrade(alembic_config(), "f6b2d4c8e013")

    assert _rule_lists(db) == [(_DEFAULT_RULES,)]


def test_sampling_rule_lists_round_trips_with_only_the_default(migrated_db) -> None:
    config, db = migrated_db

    command.downgrade(config, BEFORE_SAMPLING_RULES)
    assert "sampling_rule_lists" not in _tables(db)

    command.upgrade(config, "head")
    assert _rule_lists(db) == [("mid-month: day 15",)]


@pytest.mark.parametrize(
    "statements",
    [
        ["INSERT INTO sampling_rule_lists (rules) VALUES ('salary: workday 25')"],
        ["UPDATE sampling_rule_lists SET rules = 'salary: day 25'"],
    ],
    ids=["a second list", "a non-default list"],
)
def test_downgrade_refuses_rather_than_dropping_a_changed_rule_list(migrated_db, statements) -> None:
    config, db = migrated_db
    _exec(db, *statements)

    with pytest.raises(RuntimeError, match="sampling rules"):
        command.downgrade(config, BEFORE_SAMPLING_RULES)
    assert "sampling_rule_lists" in _tables(db), "refusal must leave the schema untouched"


@pytest.fixture
def before_state_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Config, Path]:
    db = tmp_path / "kohle.db"
    db.touch()
    monkeypatch.setenv("KOHLE_DB", str(db))
    config = alembic_config()
    command.upgrade(config, BEFORE_STATE_ENTRIES)
    return config, db


def _calendar_entries(db: Path) -> list[tuple[str, str]]:
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT effective_from, code FROM calendar_entries ORDER BY effective_from").fetchall()
    conn.close()
    return rows


def test_state_setting_becomes_the_start_entry_and_leaves_settings(before_state_entries) -> None:
    config, db = before_state_entries
    _exec(db, "INSERT INTO settings (key, value) VALUES ('state', 'BY')")

    command.upgrade(config, "head")

    assert _calendar_entries(db) == [("0001-01-01", "DE-BY")]
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM settings WHERE key = 'state'").fetchone() == (0,)
    conn.close()


def test_start_entry_reads_back_as_the_start_sentinel_through_the_model(before_state_entries) -> None:
    config, db = before_state_entries
    _exec(db, "INSERT INTO settings (key, value) VALUES ('state', 'BY')")
    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{db}")
    with Session(engine) as session:
        entry = session.query(CalendarEntry).one()
        assert (entry.effective_from, entry.code) == (START, "DE-BY")
    engine.dispose()


def test_an_unset_state_creates_no_entry(before_state_entries) -> None:
    config, db = before_state_entries

    command.upgrade(config, "head")

    assert _calendar_entries(db) == []


def test_calendar_entries_round_trip_a_start_only_history(migrated_db) -> None:
    config, db = migrated_db
    _exec(db, "INSERT INTO calendar_entries (effective_from, code) VALUES ('0001-01-01', 'DE-BW')")

    command.downgrade(config, BEFORE_STATE_ENTRIES)
    assert {"calendar_entries", "state_entries"}.isdisjoint(_tables(db))
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT value FROM settings WHERE key = 'state'").fetchone() == ("BW",)
    conn.close()

    command.upgrade(config, "head")
    assert _calendar_entries(db) == [("0001-01-01", "DE-BW")]


def test_downgrade_refuses_rather_than_dropping_a_move(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO calendar_entries (effective_from, code) VALUES ('0001-01-01', 'DE-BY')",
        "INSERT INTO calendar_entries (effective_from, code) VALUES ('2026-01-01', 'DE-NI')",
    )

    with pytest.raises(RuntimeError, match="state history"):
        command.downgrade(config, BEFORE_STATE_ENTRIES)
    # The downgrades above the refusing one are already stamped, so the rows sit in the old table.
    assert "state_entries" in _tables(db), "refusal must not drop the history"


def test_cap_entries_upgrade_adds_an_empty_table_and_downgrade_drops_it(migrated_db) -> None:
    config, db = migrated_db
    assert "cap_entries" in _tables(db)

    command.downgrade(config, BEFORE_CAP_ENTRIES)

    assert "cap_entries" not in _tables(db)


def test_downgrade_refuses_rather_than_dropping_caps(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Groceries', 'expense', NULL, NULL, '2026-01-01')",
        "INSERT INTO cap_entries (account_id, effective_from, amount, rule) "
        "VALUES (2, '2026-01-01', 300, 'day 1')",
    )

    with pytest.raises(RuntimeError, match="spending caps"):
        command.downgrade(config, BEFORE_CAP_ENTRIES)
    assert "cap_entries" in _tables(db), "refusal must leave the schema untouched"


def test_an_end_entry_must_null_amount_and_rule_together(migrated_db) -> None:
    _, db = migrated_db
    _exec(
        db,
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Groceries', 'expense', NULL, NULL, '2026-01-01')",
    )

    with pytest.raises(sqlite3.IntegrityError):
        _exec(db, "INSERT INTO cap_entries (account_id, effective_from, amount) VALUES (2, '2026-01-01', 5)")


_AWKWARD_PATTERNS = ["REWE", r"\d{4} MIETE", """it's "x" \\d""", "^DE89370400440532013000$", "tab\there"]


@pytest.fixture
def before_rule_conditions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Config, Path]:
    db = tmp_path / "kohle.db"
    db.touch()
    monkeypatch.setenv("KOHLE_DB", str(db))
    config = alembic_config()
    command.upgrade(config, BEFORE_RULE_CONDITIONS)
    return config, db


def _seed_old_rules(db: Path) -> None:
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Groceries', 'expense', NULL, NULL, '2026-01-01')"
    )
    for position, pattern in enumerate(_AWKWARD_PATTERNS, start=1):
        conn.execute(
            "INSERT INTO rules (id, pattern, account_id, priority, created_at, deleted_at) "
            "VALUES (?, ?, 2, ?, '2026-01-01', ?)",
            (position, pattern, 100 + position, "2026-02-01" if position == 2 else None),
        )
    conn.execute(
        "INSERT INTO units (id, kind, identifier, name, created_at) VALUES (1, 'currency', 'EUR', 'Euro', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO journal_entries (id, entry_date, reference, description, created_at) "
        "VALUES (1, '2026-03-01', 'ref-1', 'REWE', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO classifications "
        "(id, journal_entry_id, proposed_account_id, matched_rule_id, final_account_id, corrected, created_at) "
        "VALUES (1, 1, 2, 3, 2, 0, '2026-01-01')"
    )
    conn.commit()
    conn.close()


def test_rules_become_one_any_field_condition_keeping_id_and_classification(before_rule_conditions) -> None:
    from kohle.use_cases.conditions import When, parse_stored_when

    config, db = before_rule_conditions
    _seed_old_rules(db)

    command.upgrade(config, "head")

    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT id, condition, account_id, priority, deleted_at, note FROM rules ORDER BY id").fetchall()
    matched = conn.execute("SELECT matched_rule_id FROM classifications").fetchall()
    columns = {r[1] for r in conn.execute("PRAGMA table_info(rules)")}
    conn.close()
    assert "pattern" not in columns
    assert [r[0] for r in rows] == [1, 2, 3, 4, 5]
    assert [r[2:4] for r in rows] == [(2, 101), (2, 102), (2, 103), (2, 104), (2, 105)]
    assert [r[4] is not None for r in rows] == [False, True, False, False, False]
    assert [r[5] for r in rows] == [None] * 5
    assert [parse_stored_when(r[1]).unwrap() for r in rows] == [When(any_field=p) for p in _AWKWARD_PATTERNS]
    assert matched == [(3,)]


def test_rule_conditions_round_trip_when_every_rule_is_a_plain_pattern(before_rule_conditions) -> None:
    config, db = before_rule_conditions
    _seed_old_rules(db)
    command.upgrade(config, "head")
    _exec(db, "DELETE FROM payday_entries")

    command.downgrade(config, BEFORE_RULE_CONDITIONS)

    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT id, pattern FROM rules ORDER BY id").fetchall()
    conn.close()
    assert rows == list(enumerate(_AWKWARD_PATTERNS, start=1))


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE rules SET note = 'x' WHERE id = 1",
        "UPDATE rules SET condition = '{ any_field = \"a\", other = \"b\" }' WHERE id = 1",
    ],
)
def test_downgrade_refuses_rather_than_dropping_a_note_or_a_richer_condition(migrated_db, statement) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Groceries', 'expense', NULL, NULL, '2026-01-01')",
        "INSERT INTO rules (id, condition, account_id, priority, created_at) "
        "VALUES (1, '{ any_field = \"REWE\" }', 2, 100, '2026-01-01')",
        statement,
    )

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_RULE_CONDITIONS)
    assert "classification rule" in str(exc_info.value)
    assert "condition" in {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(rules)")}


BEFORE_RERUN_RULE = "c9e1a7d35b02"


def _seed_classification(db: Path, matched: str, rerun: str) -> None:
    _exec(
        db,
        "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
        "VALUES (2, 'Groceries', 'expense', NULL, NULL, '2026-01-01')",
        "INSERT INTO rules (id, condition, account_id, priority, created_at) "
        "VALUES (1, '{ any_field = \"REWE\" }', 2, 100, '2026-01-01')",
        "INSERT INTO journal_entries (id, entry_date, reference, description, created_at) "
        "VALUES (1, '2026-03-01', 'ref-1', 'REWE', '2026-01-01')",
        "INSERT INTO classifications "
        "(id, journal_entry_id, proposed_account_id, matched_rule_id, rerun_rule_id, final_account_id, corrected, created_at) "
        f"VALUES (1, 1, 2, {matched}, {rerun}, 2, 0, '2026-01-01')",
    )


def test_rerun_rule_column_has_its_foreign_key_and_check(migrated_db) -> None:
    _, db = migrated_db
    conn = sqlite3.connect(db)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(classifications)")}
    foreign_keys = {(r[2], r[3]) for r in conn.execute("PRAGMA foreign_key_list(classifications)")}
    ddl = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'classifications'").fetchone()[0]
    conn.close()

    assert "rerun_rule_id" in columns
    assert ("rules", "rerun_rule_id") in foreign_keys
    assert "ck_classification_one_rule" in ddl
    with pytest.raises(sqlite3.IntegrityError):
        _seed_classification(db, matched="1", rerun="1")


def test_rerun_rule_round_trips_when_no_line_was_moved(migrated_db) -> None:
    config, db = migrated_db
    _seed_classification(db, matched="1", rerun="NULL")

    command.downgrade(config, BEFORE_RERUN_RULE)

    conn = sqlite3.connect(db)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(classifications)")}
    rows = conn.execute("SELECT id, matched_rule_id FROM classifications").fetchall()
    conn.close()
    assert "rerun_rule_id" not in columns
    assert rows == [(1, 1)]


def test_downgrade_refuses_rather_than_dropping_a_rerun_rule(migrated_db) -> None:
    config, db = migrated_db
    _seed_classification(db, matched="NULL", rerun="1")

    with pytest.raises(RuntimeError) as exc_info:
        command.downgrade(config, BEFORE_RERUN_RULE)

    assert "moved by `kohle-cli classification-rules run`" in str(exc_info.value)
    assert "rerun_rule_id" in {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(classifications)")}


# 184: calendar codes.


@pytest.fixture
def before_calendar_codes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Config, Path]:
    """A ledger one revision before the codes became ISO, holding a live start
    entry, a live move, a soft-deleted entry and the groups that wrote them."""
    db = tmp_path / "kohle.db"
    db.touch()
    monkeypatch.setenv("KOHLE_DB", str(db))
    config = alembic_config()
    command.upgrade(config, BEFORE_CALENDAR_CODES)
    _exec(
        db,
        "INSERT INTO state_entries (id, effective_from, state) VALUES (1, '0001-01-01', 'BY')",
        "INSERT INTO state_entries (id, effective_from, state) VALUES (2, '2026-01-01', 'NI')",
        "INSERT INTO state_entries (id, effective_from, state, deleted_at) "
        "VALUES (3, '2025-01-01', 'BW', '2026-01-01 10:00:00')",
        "INSERT INTO operation_groups (id, created_at, label, undoable) "
        "VALUES (1, '2026-01-01 10:00:00', 'workday-calendar set start BY', 1)",
        "INSERT INTO operation_groups (id, created_at, label, undoable) "
        "VALUES (2, '2026-01-02 10:00:00', 'workday-calendar set 2026-01-01 NI', 1)",
        "INSERT INTO operations (group_id, entity_type, entity_id, action) VALUES (1, 'state_entries', 1, 'create')",
        "INSERT INTO operations (group_id, entity_type, entity_id, action, field, state, after_state) "
        "VALUES (2, 'state_entries', 2, 'update', 'state', 'NW', 'NI')",
    )
    return config, db


def _stored_codes(db: Path) -> list[tuple[int, str]]:
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT id, code FROM calendar_entries ORDER BY id").fetchall()
    conn.close()
    return rows


def _state_trail(db: Path) -> list[tuple]:
    conn = sqlite3.connect(db)
    rows = conn.execute(
        "SELECT entity_type, entity_id, field, state, after_state FROM operations ORDER BY id"
    ).fetchall()
    conn.close()
    return rows


def test_calendar_codes_upgrade_renames_and_prefixes_live_and_deleted_rows(before_calendar_codes) -> None:
    config, db = before_calendar_codes

    command.upgrade(config, "head")

    assert "state_entries" not in _tables(db)
    assert _stored_codes(db) == [(1, "DE-BY"), (2, "DE-NI"), (3, "DE-BW")]


def test_calendar_codes_upgrade_rewrites_the_trail_and_keeps_labels(before_calendar_codes) -> None:
    config, db = before_calendar_codes

    command.upgrade(config, "head")

    assert _state_trail(db) == [
        ("calendar_entries", 1, None, None, None),
        ("calendar_entries", 2, "code", "DE-NW", "DE-NI"),
    ]
    conn = sqlite3.connect(db)
    labels = [r[0] for r in conn.execute("SELECT label FROM operation_groups ORDER BY id")]
    conn.close()
    assert labels == ["workday-calendar set start BY", "workday-calendar set 2026-01-01 NI"]


def test_the_partial_index_is_recreated_with_its_where_under_the_new_name(before_calendar_codes) -> None:
    config, db = before_calendar_codes

    command.upgrade(config, "head")

    conn = sqlite3.connect(db)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    (sql,) = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'uq_calendar_entry_effective_from'"
    ).fetchone()
    conn.close()
    assert "uq_state_entry_effective_from" not in names
    assert "UNIQUE" in sql.upper()
    assert "WHERE deleted_at IS NULL" in sql
    # A soft-deleted row shares its date with a live one: the index is partial.
    _exec(db, "INSERT INTO calendar_entries (effective_from, code) VALUES ('2025-01-01', 'DE')")
    with pytest.raises(sqlite3.IntegrityError):
        _exec(db, "INSERT INTO calendar_entries (effective_from, code) VALUES ('2025-01-01', 'DE-BY')")


def test_a_group_recorded_before_the_upgrade_is_undone_after_it_and_restores_a_de_code(
    before_calendar_codes,
) -> None:
    config, db = before_calendar_codes
    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{db}")
    try:
        with Session(engine) as session:
            Undo(session).execute(2).unwrap()
        with Session(engine) as session:
            assert session.scalars(select(CalendarEntry.code).where(CalendarEntry.id == 2)).one() == "DE-NW"
        with Session(engine) as session:
            Redo(session).execute().unwrap()
        with Session(engine) as session:
            assert session.scalars(select(CalendarEntry.code).where(CalendarEntry.id == 2)).one() == "DE-NI"
    finally:
        engine.dispose()


def test_calendar_codes_downgrade_round_trips_rows_trail_and_index(before_calendar_codes) -> None:
    config, db = before_calendar_codes
    command.upgrade(config, "head")
    _exec(db, "DELETE FROM payday_entries")

    command.downgrade(config, BEFORE_CALENDAR_CODES)

    assert "calendar_entries" not in _tables(db)
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT id, state FROM state_entries ORDER BY id").fetchall() == [
        (1, "BY"), (2, "NI"), (3, "BW"),
    ]  # fmt: skip
    (sql,) = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'uq_state_entry_effective_from'"
    ).fetchone()
    conn.close()
    assert "WHERE deleted_at IS NULL" in sql
    assert _state_trail(db) == [
        ("state_entries", 1, None, None, None),
        ("state_entries", 2, "state", "NW", "NI"),
    ]
    command.upgrade(config, "head")
    assert _stored_codes(db) == [(1, "DE-BY"), (2, "DE-NI"), (3, "DE-BW")]


@pytest.mark.parametrize("code", ["DE", "FR-75"])
def test_calendar_codes_downgrade_refuses_a_code_the_old_schema_cannot_hold(migrated_db, code: str) -> None:
    config, db = migrated_db
    _exec(db, f"INSERT INTO calendar_entries (effective_from, code) VALUES ('0001-01-01', '{code}')")

    with pytest.raises(RuntimeError, match=f"workday calendar history holds {code}"):
        command.downgrade(config, BEFORE_CALENDAR_CODES)

    assert "calendar_entries" in _tables(db), "refusal must leave the schema untouched"


def test_calendar_codes_downgrade_refuses_a_foreign_code_only_the_trail_holds(migrated_db) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO calendar_entries (id, effective_from, code) VALUES (1, '0001-01-01', 'DE-BY')",
        "INSERT INTO operation_groups (id, created_at, undoable) VALUES (1, '2026-01-01 10:00:00', 1)",
        "INSERT INTO operations (group_id, entity_type, entity_id, action, field, state, after_state) "
        "VALUES (1, 'calendar_entries', 1, 'update', 'code', 'FR-75', 'DE-BY')",
    )

    with pytest.raises(RuntimeError, match="FR-75"):
        command.downgrade(config, BEFORE_CALENDAR_CODES)


def test_payday_entries_upgrade_adds_a_table_with_a_partial_unique_index(migrated_db) -> None:
    _, db = migrated_db
    assert "payday_entries" in _tables(db)
    conn = sqlite3.connect(db)
    (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'uq_payday_entry_effective_from'").fetchone()
    conn.close()
    assert "UNIQUE" in sql.upper()
    assert "WHERE deleted_at IS NULL" in sql
    _exec(db, "INSERT INTO payday_entries (effective_from, rule, employer, deleted_at) "
              "VALUES ('2025-01-01', 'day 25', NULL, '2026-01-01 10:00:00')")
    _exec(db, "INSERT INTO payday_entries (effective_from, rule) VALUES ('2025-01-01', 'day 25')")
    with pytest.raises(sqlite3.IntegrityError):
        _exec(db, "INSERT INTO payday_entries (effective_from, rule) VALUES ('2025-01-01', 'day 26')")


def test_payday_entries_round_trip_an_empty_table(migrated_db) -> None:
    config, db = migrated_db

    command.downgrade(config, BEFORE_PAYDAY_ENTRIES)
    assert "payday_entries" not in _tables(db)

    command.upgrade(config, "head")
    assert "payday_entries" in _tables(db)


@pytest.mark.parametrize("deleted_at", ["NULL", "'2026-01-01 10:00:00'"])
def test_payday_entries_downgrade_refuses_a_row_live_or_soft_deleted(migrated_db, deleted_at: str) -> None:
    config, db = migrated_db
    _exec(
        db,
        "INSERT INTO payday_entries (effective_from, rule, employer, deleted_at) "
        f"VALUES ('0001-01-01', 'last workday', 'Acme GmbH', {deleted_at})",
    )

    with pytest.raises(RuntimeError, match="payday"):
        command.downgrade(config, BEFORE_PAYDAY_ENTRIES)

    assert "payday_entries" in _tables(db), "refusal must leave the table in place"


# 186: the salary rule becomes the start payday entry.

BEFORE_SAMPLING_WITHOUT_SALARY = "c9e3a5f1b872"
_ONLY_MID_MONTH = "mid-month: day 15"


@pytest.fixture
def before_salary_strip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Config, Path]:
    db = tmp_path / "kohle.db"
    db.touch()
    monkeypatch.setenv("KOHLE_DB", str(db))
    config = alembic_config()
    command.upgrade(config, BEFORE_SAMPLING_WITHOUT_SALARY)
    return config, db


def _set_list(db: Path, rules: str) -> None:
    _exec(db, f"UPDATE sampling_rule_lists SET rules = '{rules}'")


def _payday_rows(db: Path) -> list[tuple]:
    conn = sqlite3.connect(db)
    rows = conn.execute(
        "SELECT effective_from, rule, employer, deleted_at FROM payday_entries ORDER BY id"
    ).fetchall()
    conn.close()
    return rows


def test_a_salary_rule_becomes_the_start_payday_and_leaves_the_list(before_salary_strip) -> None:
    config, db = before_salary_strip
    _set_list(db, "mid-month: day 15; salary: workday 25")

    command.upgrade(config, "head")

    assert _payday_rows(db) == [("0001-01-01", "workday 25", None, None)]
    assert _rule_lists(db) == [(_ONLY_MID_MONTH,)]


def test_the_converted_rule_is_the_canonical_text(before_salary_strip) -> None:
    config, db = before_salary_strip
    _set_list(db, "mid-month: day 15; salary:   last   workday ")

    command.upgrade(config, "head")

    assert _payday_rows(db) == [("0001-01-01", "last workday", None, None)]


def test_an_unreadable_salary_rule_is_dropped_with_no_entry(before_salary_strip) -> None:
    config, db = before_salary_strip
    _set_list(db, "mid-month: day 15; salary: fortnightly")

    command.upgrade(config, "head")

    assert _payday_rows(db) == []
    assert _rule_lists(db) == [(_ONLY_MID_MONTH,)]


def test_two_salary_items_are_both_dropped_with_no_entry(before_salary_strip) -> None:
    config, db = before_salary_strip
    _set_list(db, "mid-month: day 15; salary: last workday; salary: day 25")

    command.upgrade(config, "head")

    assert _payday_rows(db) == []
    assert _rule_lists(db) == [(_ONLY_MID_MONTH,)]


def test_a_live_start_payday_is_kept_and_no_second_entry_is_made(before_salary_strip) -> None:
    config, db = before_salary_strip
    _exec(db, "INSERT INTO payday_entries (effective_from, rule, employer) VALUES ('0001-01-01', 'day 28', 'Acme')")

    command.upgrade(config, "head")

    assert _payday_rows(db) == [("0001-01-01", "day 28", "Acme", None)]
    assert _rule_lists(db) == [(_ONLY_MID_MONTH,)]


def test_a_dated_only_payday_history_gains_the_start_entry(before_salary_strip) -> None:
    config, db = before_salary_strip
    _exec(db, "INSERT INTO payday_entries (effective_from, rule) VALUES ('2027-02-01', 'last thu')")

    command.upgrade(config, "head")

    assert sorted(_payday_rows(db)) == [
        ("0001-01-01", "last workday", None, None),
        ("2027-02-01", "last thu", None, None),
    ]


def test_a_soft_deleted_start_payday_does_not_block_the_conversion(before_salary_strip) -> None:
    config, db = before_salary_strip
    _exec(
        db,
        "INSERT INTO payday_entries (effective_from, rule, deleted_at) "
        "VALUES ('0001-01-01', 'day 28', '2026-01-01 10:00:00')",
    )

    command.upgrade(config, "head")

    assert [r[:2] for r in _payday_rows(db) if r[3] is None] == [("0001-01-01", "last workday")]


def test_a_salary_only_list_becomes_the_payday_and_the_mid_month_list(before_salary_strip) -> None:
    config, db = before_salary_strip
    _set_list(db, "salary: workday 25")

    command.upgrade(config, "head")

    assert _payday_rows(db) == [("0001-01-01", "workday 25", None, None)]
    assert _rule_lists(db) == [(_ONLY_MID_MONTH,)]


def test_every_row_is_stripped_and_an_old_sampling_group_undone_exposes_a_salary_free_list(
    before_salary_strip,
) -> None:
    config, db = before_salary_strip
    _set_list(db, "mid-month: day 15; salary: last workday")
    _exec(
        db,
        "INSERT INTO sampling_rule_lists (id, rules) VALUES (2, 'salary: day 25; mid-month: day 10')",
        "INSERT INTO sampling_rule_lists (id, rules, deleted_at) VALUES (3, 'salary: day 26', '2026-01-01 10:00:00')",
        "INSERT INTO operation_groups (id, created_at, label, undoable) "
        "VALUES (1, '2026-01-01 10:00:00', 'net-worth-sampling set salary: day 25; mid-month: day 10', 1)",
        "INSERT INTO operations (group_id, entity_type, entity_id, action) "
        "VALUES (1, 'sampling_rule_lists', 2, 'create')",
    )

    command.upgrade(config, "head")

    assert _rule_lists(db) == [(_ONLY_MID_MONTH,), ("mid-month: day 10",), (_ONLY_MID_MONTH,)]
    engine = create_engine(f"sqlite:///{db}")
    try:
        with Session(engine) as session:
            Undo(session).execute(1).unwrap()
        with Session(engine) as session:
            ctx = DbTransactionContext(session)
            current = current_sampling_rules(ctx).unwrap()
            assert [r.role for r in current] == [Role.mid_month]
    finally:
        engine.dispose()


def test_a_new_ledger_built_by_init_holds_the_mid_month_list_and_no_payday(
    write_init_toml, run_init
) -> None:
    write_init_toml('workday-calendar = "DE-BY"\n')

    assert run_init().exit_code == 0

    db = Path(os.environ["KOHLE_DB"])
    assert _rule_lists(db) == [(_ONLY_MID_MONTH,)]
    assert _payday_rows(db) == []
    result = CliRunner().invoke(
        cli, ["report", "net-worth-history", "--from", "2026-10-01", "--to", "2026-10-31"]
    )
    assert result.exit_code == 0, result.output
    assert [ln.split()[0] for ln in result.output.splitlines()[2:-1]] == ["2026-10-15", "2026-10-31"]
    assert result.output.splitlines()[-1].endswith('`kohle-cli payday set --from start "<rule>"`')


def test_plain_upgrade_without_the_attribute_converts_the_seeded_default(before_salary_strip) -> None:
    config, db = before_salary_strip

    command.upgrade(config, "head")

    assert _payday_rows(db) == [("0001-01-01", "last workday", None, None)]
    assert _rule_lists(db) == [(_ONLY_MID_MONTH,)]


def test_the_converted_entry_has_no_group_and_a_replacing_set_is_one_update_group_undone_to_it(
    before_salary_strip, tmp_path: Path
) -> None:
    config, db = before_salary_strip
    command.upgrade(config, "head")
    conn = sqlite3.connect(db)
    groups_before = conn.execute("SELECT COUNT(*) FROM operation_groups").fetchone()[0]
    conn.close()
    session_factory = make_session_factory(make_engine(f"sqlite:///{db}"))

    result = CliRunner().invoke(cli, ["payday", "set", "--from", "start", "last thu"], obj=session_factory)

    assert result.exit_code == 0, result.output
    conn = sqlite3.connect(db)
    rows = conn.execute(
        "SELECT o.action, o.field, o.state, o.after_state FROM operations o "
        "JOIN operation_groups g ON g.id = o.group_id WHERE g.label LIKE 'payday set%'"
    ).fetchall()
    groups_after = conn.execute("SELECT COUNT(*) FROM operation_groups").fetchone()[0]
    conn.close()
    assert groups_before == 0
    assert groups_after == 1
    assert rows == [("update", "rule", "last workday", "last thu")]
    undone = CliRunner().invoke(cli, ["undo"], obj=session_factory)
    assert undone.exit_code == 0, undone.output
    assert _payday_rows(db) == [("0001-01-01", "last workday", None, None)]


def test_downgrade_appends_the_start_rule_to_the_current_list_and_keeps_the_payday_entries(
    before_salary_strip,
) -> None:
    config, db = before_salary_strip
    _set_list(db, "mid-month: day 15; salary: workday 25")
    command.upgrade(config, "head")

    command.downgrade(config, BEFORE_SAMPLING_WITHOUT_SALARY)

    assert _rule_lists(db) == [("mid-month: day 15; salary: workday 25",)]
    assert _payday_rows(db) == [("0001-01-01", "workday 25", None, None)]


def test_upgrade_downgrade_upgrade_ends_where_the_first_upgrade_did(before_salary_strip) -> None:
    config, db = before_salary_strip
    _set_list(db, "mid-month: day 15; salary: workday 25")
    command.upgrade(config, "head")
    first = (_rule_lists(db), _payday_rows(db))

    command.downgrade(config, BEFORE_SAMPLING_WITHOUT_SALARY)
    command.upgrade(config, "head")

    assert (_rule_lists(db), _payday_rows(db)) == first


def test_downgrade_with_no_start_payday_appends_nothing(before_salary_strip) -> None:
    config, db = before_salary_strip
    _set_list(db, "mid-month: day 15; salary: fortnightly")
    command.upgrade(config, "head")

    command.downgrade(config, BEFORE_SAMPLING_WITHOUT_SALARY)

    assert _rule_lists(db) == [(_ONLY_MID_MONTH,)]


# 188: the salary account on a payday entry.

BEFORE_PAYDAY_ACCOUNT = "d2f8b6a4c391"
_INCOME_ACCOUNT = (
    "INSERT INTO accounts (id, name, type, iban, parent_id, created_at) "
    "VALUES (2, 'Salary', 'income', NULL, NULL, '2026-01-01')"
)


@pytest.fixture
def before_payday_account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Config, Path]:
    db = tmp_path / "kohle.db"
    db.touch()
    monkeypatch.setenv("KOHLE_DB", str(db))
    config = alembic_config()
    command.upgrade(config, BEFORE_PAYDAY_ACCOUNT)
    return config, db


def _payday_index_sql(db: Path) -> str:
    conn = sqlite3.connect(db)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'uq_payday_entry_effective_from'").fetchone()[0]
    conn.close()
    return sql


def test_payday_account_upgrade_keeps_rows_rule_only_with_a_foreign_key_and_the_partial_index(
    before_payday_account,
) -> None:
    config, db = before_payday_account
    _exec(
        db,
        "INSERT INTO payday_entries (effective_from, rule, employer) VALUES ('2026-03-01', 'last workday', 'Acme')",
    )

    command.upgrade(config, "head")

    conn = sqlite3.connect(db)
    assert conn.execute("SELECT effective_from, rule, employer, account_id FROM payday_entries ORDER BY id").fetchall() == [
        ("0001-01-01", "last workday", None, None), ("2026-03-01", "last workday", "Acme", None),
    ]
    fks = conn.execute("PRAGMA foreign_key_list(payday_entries)").fetchall()
    conn.close()
    assert [(r[2], r[3], r[4]) for r in fks] == [("accounts", "account_id", "id")]
    assert "deleted_at IS NULL" in _payday_index_sql(db)


def test_payday_account_index_stays_unique_among_live_rows_only(before_payday_account) -> None:
    config, db = before_payday_account
    command.upgrade(config, "head")
    _exec(
        db,
        "INSERT INTO payday_entries (effective_from, rule, deleted_at) VALUES ('2027-01-01', 'day 1', '2026-01-01')",
        "INSERT INTO payday_entries (effective_from, rule) VALUES ('2027-01-01', 'day 2')",
    )

    with pytest.raises(sqlite3.IntegrityError):
        _exec(db, "INSERT INTO payday_entries (effective_from, rule) VALUES ('2027-01-01', 'day 3')")


def test_payday_account_downgrade_round_trips_when_no_account_was_ever_set(before_payday_account) -> None:
    config, db = before_payday_account
    _exec(db, "INSERT INTO payday_entries (effective_from, rule) VALUES ('2027-01-01', 'day 1')")
    command.upgrade(config, "head")

    command.downgrade(config, BEFORE_PAYDAY_ACCOUNT)

    conn = sqlite3.connect(db)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(payday_entries)")}
    conn.close()
    assert "account_id" not in columns
    assert _payday_rows(db)[-1] == ("2027-01-01", "day 1", None, None)
    assert "deleted_at IS NULL" in _payday_index_sql(db)


@pytest.mark.parametrize("deleted_at", ["NULL", "'2026-01-01 10:00:00'"])
def test_payday_account_downgrade_refuses_while_an_entry_holds_an_account(before_payday_account, deleted_at) -> None:
    config, db = before_payday_account
    command.upgrade(config, "head")
    _exec(
        db,
        _INCOME_ACCOUNT,
        "INSERT INTO payday_entries (effective_from, rule, account_id, deleted_at) "
        f"VALUES ('2026-03-01', 'day 1', 2, {deleted_at})",
    )

    with pytest.raises(RuntimeError, match="Refusing to downgrade"):
        command.downgrade(config, BEFORE_PAYDAY_ACCOUNT)

    conn = sqlite3.connect(db)
    assert "account_id" in {r[1] for r in conn.execute("PRAGMA table_info(payday_entries)")}
    conn.close()


def test_payday_account_downgrade_refuses_on_an_account_id_trail_operation_alone(before_payday_account) -> None:
    config, db = before_payday_account
    command.upgrade(config, "head")
    _exec(
        db,
        "INSERT INTO operation_groups (id, created_at) VALUES (1, '2026-01-01 10:00:00')",
        "INSERT INTO operations (group_id, entity_type, entity_id, action, field) "
        "VALUES (1, 'payday_entries', 1, 'update', 'account_id')",
    )

    with pytest.raises(RuntimeError, match="Refusing to downgrade"):
        command.downgrade(config, BEFORE_PAYDAY_ACCOUNT)
