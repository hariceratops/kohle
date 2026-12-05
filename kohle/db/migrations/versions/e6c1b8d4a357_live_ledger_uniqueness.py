"""live ledger uniqueness

Turns every unique key of journal entries, journal lines, classifications and
splits into a partial unique index over live rows, under the same name. Their
`deleted_at` columns already exist.

Revision ID: e6c1b8d4a357
Revises: d9b3f6a1c824
Create Date: 2026-12-01 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e6c1b8d4a357'
down_revision: str | Sequence[str] | None = 'd9b3f6a1c824'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UNIQUE_KEYS: dict[str, dict[str, list[str]]] = {
    'journal_entries': {'uq_journal_entry_reference': ['reference'], 'uq_journal_entry_reverses': ['reverses_entry_id']},
    'journal_lines': {
        'uq_journal_line_entry_account_unit_side': ['entry_id', 'account_id', 'unit_id', 'is_debit'],
    },
    'classifications': {
        'uq_classification_journal_entry': ['journal_entry_id'],
        'uq_classification_mirror_of': ['mirror_of_entry_id'],
        'uq_classification_completion': ['completion_entry_id'],
    },
    'splits': {'uq_split_journal_entry': ['journal_entry_id']},
}


def upgrade() -> None:
    """Upgrade schema."""
    for table, keys in _UNIQUE_KEYS.items():
        # Batch mode: SQLite cannot drop a constraint from an existing table.
        with op.batch_alter_table(table) as batch_op:
            for name in keys:
                batch_op.drop_constraint(name, type_='unique')
        for name, columns in keys.items():
            op.create_index(name, table, columns, unique=True, sqlite_where=sa.text('deleted_at IS NULL'))


def _refuse_if_unrepresentable() -> None:
    """The previous schema's code reads every row, and its full unique
    constraints cannot be rebuilt over a key that a deleted row shares."""
    conn = op.get_bind()
    held = {
        table: conn.execute(sa.text(f"SELECT COUNT(*) FROM {table} WHERE deleted_at IS NOT NULL")).scalar_one()
        for table in sorted(_UNIQUE_KEYS)
    }
    deleted = ", ".join(f"{count} in {table}" for table, count in held.items() if count)

    if deleted:
        raise RuntimeError(
            f"Refusing to downgrade: the ledger holds deleted rows ({deleted}), and the previous "
            "schema would read them as live.\n"
            "Back up kohle.db first if you really mean to."
        )


def downgrade() -> None:
    """Downgrade schema."""
    _refuse_if_unrepresentable()

    for table, keys in _UNIQUE_KEYS.items():
        for name in keys:
            op.drop_index(name, table_name=table)
        with op.batch_alter_table(table) as batch_op:
            for name, columns in keys.items():
                batch_op.create_unique_constraint(name, columns)
