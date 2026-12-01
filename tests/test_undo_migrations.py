"""Migrations a, b and c of the undo feature.

Issue 137, 140, 142. Design `dev/design/undo-delete-edit.md` §11, §17.5.
"""

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from click.testing import CliRunner

from kohle.app.cli.cli import cli
from kohle.db.schema import HEAD_REVISION, alembic_config

BEFORE_LABELS = "a9d3c7e1b406"
OPERATION_LABELS = "c4f8a2d19e73"
LIVE_UNIQUENESS = "d9b3f6a1c824"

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
    row = {**_ROWS[table], **overrides}
    columns = ", ".join(f'"{name}"' for name in row)
    conn = sqlite3.connect(db)
    try:
        conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        conn.commit()
    finally:
        conn.close()


def _schema(db: Path) -> dict[str, set[tuple]]:
    """Each table's columns, unique keys and CHECKs, whatever order or quoting
    a table rebuild left them in."""
    conn = sqlite3.connect(db)
    schema: dict[str, set[tuple]] = {}
    for table in _ROWS:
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
    assert HEAD_REVISION == LIVE_UNIQUENESS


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
    listed = CliRunner().invoke(cli, ["list-operations"])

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


# TODO(issue 142): migration c: round trip when empty; refuse a downgrade with a soft-deleted row; partial indexes allow a soft-deleted and a live row to share a key but not two live ones; duplicate messages unchanged.
@pytest.mark.xfail(reason="scaffold: issue 142", strict=True)
def test_undo_migrations_placeholder() -> None:
    raise NotImplementedError
