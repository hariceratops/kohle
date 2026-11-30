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
    assert HEAD_REVISION == OPERATION_LABELS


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


# TODO(issue 140, 142): migrations b and c: round trip when empty; refuse a downgrade with a soft-deleted row; partial indexes allow a soft-deleted and a live row to share a key but not two live ones; duplicate messages unchanged.
@pytest.mark.xfail(reason="scaffold: issue 140, 142", strict=True)
def test_undo_migrations_placeholder() -> None:
    raise NotImplementedError
