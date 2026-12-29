"""Migrations a, b and c of the undo feature.

Issue 137, 140, 142. Design `dev/design/undo-delete-edit.md` §11, §17.5.
"""

import sqlite3
from collections.abc import Iterable
from pathlib import Path

import pytest
from alembic import command
from click.testing import CliRunner

from kohle.app.cli.cli import cli
from kohle.db.schema import HEAD_REVISION, alembic_config

BEFORE_LABELS = "a9d3c7e1b406"
OPERATION_LABELS = "c4f8a2d19e73"
LIVE_UNIQUENESS = "d9b3f6a1c824"
LIVE_LEDGER = "e6c1b8d4a357"
SAMPLING_WITHOUT_SALARY = "d2f8b6a4c391"
PAYDAY_ACCOUNT = "a3d9f1c7b406"

# One row per table migration b touches, and each unique key it holds. The
# values avoid what the earlier migrations seed.
_ROWS: dict[str, dict[str, object]] = {
    "prices": {"unit_id": 1, "price_date": "2026-01-02", "price": 1, "source": "file"},
    "price_bindings": {"unit_id": 1, "plugin_name": "file", "symbol": "X1"},
    "settings": {"key": "colour", "value": "red"},
    "sampling_rule_lists": {"rules": "salary: last day"},
    "state_entries": {"effective_from": "2026-01-02", "state": "BY"},
    "cap_entries": {"account_id": 1, "effective_from": "2026-01-02", "amount": 1, "rule": "day 1"},
    "accounts": {"name": "Rent", "iban": "DE1", "type": "expense", "created_at": "2026-01-01 10:00:00"},
    "units": {"kind": "security", "identifier": "X1", "name": "Thing", "created_at": "2026-01-01 10:00:00"},
    "split_groups": {"name": "Trip", "created_at": "2026-01-01 10:00:00"},
}
# The tables migration c touches. The values avoid what the earlier migrations
# seed, and a CHECK of classifications holds each key apart.
_LEDGER_ROWS: dict[str, dict[str, object]] = {
    "journal_entries": {
        "entry_date": "2026-01-02", "reference": "r1", "description": "", "created_at": "2026-01-01 10:00:00",
    },
    "journal_lines": {
        "entry_id": 1, "account_id": 1, "unit_id": 1, "quantity": 1, "unit_price": 1, "is_debit": 1,
        "created_at": "2026-01-01 10:00:00",
    },
    "classifications": {
        "journal_entry_id": 1, "proposed_account_id": 1, "final_account_id": 1, "corrected": 0,
        "kind": "category", "created_at": "2026-01-01 10:00:00",
    },
    "splits": {"journal_entry_id": 1, "created_at": "2026-01-01 10:00:00"},
}
_KEYS: list[tuple[str, tuple[str, ...]]] = [
    ("prices", ("unit_id", "price_date")),
    ("price_bindings", ("unit_id",)),
    ("settings", ("key",)),
    ("state_entries", ("effective_from",)),
    ("cap_entries", ("account_id", "effective_from")),
    ("accounts", ("name",)),
    ("accounts", ("iban",)),
    ("units", ("identifier",)),
    ("split_groups", ("name",)),
]


def _insert(db: Path, table: str, **overrides: object) -> None:
    row = {**(_ROWS | _LEDGER_ROWS)[table], **overrides}
    columns = ", ".join(f'"{name}"' for name in row)
    conn = sqlite3.connect(db)
    try:
        conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        conn.commit()
    finally:
        conn.close()


def _schema(db: Path, tables: Iterable[str] = tuple(_ROWS)) -> dict[str, set[tuple]]:
    """Each table's columns, unique keys and CHECKs, whatever order or quoting
    a table rebuild left them in."""
    conn = sqlite3.connect(db)
    schema: dict[str, set[tuple]] = {}
    for table in tables:
        parts: set[tuple] = {("column", *r[1:]) for r in conn.execute(f"PRAGMA table_info({table})")}
        for _, name, unique, _, partial in conn.execute(f"PRAGMA index_list({table})"):
            columns = tuple(r[2] for r in conn.execute(f"PRAGMA index_info({name})"))
            parts.add(("index", columns, unique, partial))
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
        parts.add(("checks", sql.count("CHECK")))
        schema[table] = parts
    conn.close()
    return schema


def _columns(db: Path, table: str) -> set[str]:
    conn = sqlite3.connect(db)
    names = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    conn.close()
    return names


def _rows(db: Path, query: str) -> list[tuple]:
    conn = sqlite3.connect(db)
    rows = conn.execute(query).fetchall()
    conn.close()
    return rows


@pytest.fixture
def old_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    """A ledger at the revision before labels, holding one recorded group."""
    db = tmp_path / "kohle.db"
    db.touch()
    monkeypatch.setenv("KOHLE_DB", str(db))
    config = alembic_config()
    command.upgrade(config, BEFORE_LABELS)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO operation_groups (id, created_at) VALUES (1, '2026-01-01 10:00:00')")
    conn.execute(
        "INSERT INTO operations (group_id, entity_type, entity_id, action) VALUES (1, 'accounts', 1, 'create')"
    )
    conn.commit()
    conn.close()
    return db, config


def test_head_is_pinned() -> None:
    assert HEAD_REVISION == PAYDAY_ACCOUNT


def test_existing_groups_come_out_unlabelled_and_not_undoable_and_the_columns_round_trip(old_db) -> None:
    db, config = old_db

    command.upgrade(config, OPERATION_LABELS)

    assert _rows(db, "SELECT label, undoes_group_id, undoable FROM operation_groups") == [(None, None, 0)]
    assert _rows(db, "SELECT after_state FROM operations") == [(None,)]
    assert [r[2:5] for r in _rows(db, "PRAGMA foreign_key_list(operation_groups)")] == [
        ("operation_groups", "undoes_group_id", "id")
    ]

    command.downgrade(config, BEFORE_LABELS)

    assert _columns(db, "operation_groups") == {"id", "created_at"}
    assert "after_state" not in _columns(db, "operations")
    assert _rows(db, "SELECT id FROM operation_groups") == [(1,)]
    assert _rows(db, "SELECT group_id, entity_type FROM operations") == [(1, "accounts")]


def test_migrate_writes_no_group_and_the_old_one_lists_as_not_undoable(old_db) -> None:
    db, _ = old_db

    migrated = CliRunner().invoke(cli, ["migrate"])
    listed = CliRunner().invoke(cli, ["history"])

    assert migrated.exit_code == 0, migrated.output
    # The migrations seed rows with plain SQL, so the old group stays the only one.
    assert _rows(db, "SELECT COUNT(*) FROM operation_groups") == [(1,)]
    assert listed.exit_code == 0, listed.output
    (row,) = [line.split() for line in listed.output.splitlines()[2:]]
    assert row[0] == "1"
    assert row[3:] == ["not", "undoable", "accounts", "1", "created"]


def test_migration_b_adds_deleted_at_and_partial_indexes_and_round_trips(old_db) -> None:
    db, config = old_db
    command.upgrade(config, OPERATION_LABELS)
    before = _schema(db)

    command.upgrade(config, LIVE_UNIQUENESS)

    assert all("deleted_at" in _columns(db, table) for table in _ROWS)
    # (columns, unique, partial) of every unique key, and the CHECK survives.
    indexes = {(table, part[1]) for table, parts in _schema(db).items() for part in parts
               if part[0] == "index" and part[2:] == (1, 1)}
    assert indexes == set(_KEYS)
    assert ("checks", 1) in _schema(db)["cap_entries"]

    command.downgrade(config, OPERATION_LABELS)

    assert _schema(db) == before


@pytest.mark.parametrize(("table", "key"), _KEYS)
def test_a_key_is_unique_among_live_rows_only(old_db, table: str, key: tuple[str, ...]) -> None:
    db, config = old_db
    command.upgrade(config, LIVE_UNIQUENESS)
    _insert(db, table, deleted_at="2026-01-03 10:00:00")
    _insert(db, table)

    # The other key of accounts must differ, so that only `key` clashes.
    others = {"name": "Other", "iban": "DE2"} if table == "accounts" else {}
    clash = {column: value for column, value in others.items() if column not in key}
    # The message the duplicate errors match on is the one a constraint gave.
    expected = ", ".join(f"{table}.{column}" for column in key)
    with pytest.raises(sqlite3.IntegrityError, match=f"^UNIQUE constraint failed: {expected}$"):
        _insert(db, table, **clash)


@pytest.mark.parametrize("table", sorted(_ROWS))
def test_migration_b_refuses_a_downgrade_over_a_deleted_row(old_db, table: str) -> None:
    db, config = old_db
    command.upgrade(config, LIVE_UNIQUENESS)
    _insert(db, table, deleted_at="2026-01-03 10:00:00")
    before = _schema(db)

    with pytest.raises(RuntimeError, match=f"Refusing to downgrade: .*1 in {table}"):
        command.downgrade(config, OPERATION_LABELS)

    assert _schema(db) == before
    assert _rows(db, "SELECT version_num FROM alembic_version") == [(LIVE_UNIQUENESS,)]


# (table, unique key, columns every row of the key shares, columns that keep
# the third row clear of the table's other keys).
_LEDGER_KEYS: list[tuple[str, tuple[str, ...], dict[str, object], dict[str, object]]] = [
    ("journal_entries", ("reference",), {}, {}),
    ("journal_entries", ("reverses_entry_id",), {"reverses_entry_id": 7}, {"reference": "r2"}),
    ("journal_lines", ("entry_id", "account_id", "unit_id", "is_debit"), {}, {}),
    ("classifications", ("journal_entry_id",), {}, {}),
    ("classifications", ("mirror_of_entry_id",), {"kind": "mirror", "mirror_of_entry_id": 5}, {"journal_entry_id": 2}),
    (
        "classifications",
        ("completion_entry_id",),
        {"kind": "remittance", "remittance_account_id": 1, "remittance_unit_id": 1, "completion_entry_id": 6},
        {"journal_entry_id": 2},
    ),
    ("splits", ("journal_entry_id",), {}, {}),
]


def test_migration_c_makes_the_ledger_keys_partial_indexes_and_round_trips(old_db) -> None:
    db, config = old_db
    command.upgrade(config, LIVE_UNIQUENESS)
    before = _schema(db, _LEDGER_ROWS)

    command.upgrade(config, LIVE_LEDGER)

    # (columns) of every unique key of the four tables, each partial.
    indexes = {(table, part[1]) for table, parts in _schema(db, _LEDGER_ROWS).items() for part in parts
               if part[0] == "index" and part[2:] == (1, 1)}
    assert indexes == {(table, key) for table, key, _, _ in _LEDGER_KEYS}
    # The CHECKs of the rebuilt tables survive.
    assert ("checks", 4) in before["classifications"] & _schema(db, _LEDGER_ROWS)["classifications"]

    command.downgrade(config, LIVE_UNIQUENESS)

    assert _schema(db, _LEDGER_ROWS) == before
    assert _rows(db, "SELECT version_num FROM alembic_version") == [(LIVE_UNIQUENESS,)]


@pytest.mark.parametrize(("table", "key", "shared", "clash"), _LEDGER_KEYS, ids=lambda v: v if isinstance(v, str) else "")
def test_a_ledger_key_is_unique_among_live_rows_only(
    old_db, table: str, key: tuple[str, ...], shared: dict[str, object], clash: dict[str, object]
) -> None:
    db, config = old_db
    command.upgrade(config, LIVE_LEDGER)
    _insert(db, table, deleted_at="2026-01-03 10:00:00", **shared)
    _insert(db, table, **shared)

    # The message the duplicate errors match on is the one a constraint gave.
    expected = ", ".join(f"{table}.{column}" for column in key)
    with pytest.raises(sqlite3.IntegrityError, match=f"^UNIQUE constraint failed: {expected}$"):
        _insert(db, table, **shared, **clash)


@pytest.mark.parametrize("table", sorted(_LEDGER_ROWS))
def test_migration_c_refuses_a_downgrade_over_a_deleted_row(old_db, table: str) -> None:
    db, config = old_db
    command.upgrade(config, LIVE_LEDGER)
    _insert(db, table, deleted_at="2026-01-03 10:00:00")
    before = _schema(db, _LEDGER_ROWS)

    with pytest.raises(RuntimeError, match=f"Refusing to downgrade: .*1 in {table}"):
        command.downgrade(config, LIVE_UNIQUENESS)

    assert _schema(db, _LEDGER_ROWS) == before
    assert _rows(db, "SELECT version_num FROM alembic_version") == [(LIVE_LEDGER,)]


def test_migration_c_keeps_the_rows_it_rebuilds(old_db) -> None:
    db, config = old_db
    command.upgrade(config, LIVE_UNIQUENESS)
    for table in _LEDGER_ROWS:
        _insert(db, table)
    before = {table: _rows(db, f"SELECT * FROM {table}") for table in _LEDGER_ROWS}

    command.upgrade(config, LIVE_LEDGER)

    assert {table: _rows(db, f"SELECT * FROM {table}") for table in _LEDGER_ROWS} == before
