"""soft delete and live uniqueness

Gives `deleted_at` to the six tables that lack it, and turns every unique key of
those and of accounts, units and split groups into a partial unique index over
live rows, under the same name.

Revision ID: d9b3f6a1c824
Revises: c4f8a2d19e73
Create Date: 2026-11-30 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd9b3f6a1c824'
down_revision: str | Sequence[str] | None = 'c4f8a2d19e73'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Tables that gain `deleted_at` here; the others below already have it.
_NEWLY_SOFT_DELETABLE = (
    'prices', 'price_bindings', 'settings', 'sampling_rule_lists', 'state_entries', 'cap_entries',
)
_UNIQUE_KEYS: dict[str, dict[str, list[str]]] = {
    'prices': {'uq_price_unit_date': ['unit_id', 'price_date']},
    'price_bindings': {'uq_price_binding_unit': ['unit_id']},
    'settings': {'uq_setting_key': ['key']},
    'state_entries': {'uq_state_entry_effective_from': ['effective_from']},
    'cap_entries': {'uq_cap_entry_account_effective_from': ['account_id', 'effective_from']},
    'accounts': {'uq_account_name': ['name'], 'uq_account_iban': ['iban']},
    'units': {'uq_unit_identifier': ['identifier']},
    'split_groups': {'uq_split_group_name': ['name']},
}


def upgrade() -> None:
    """Upgrade schema."""
    for table in _NEWLY_SOFT_DELETABLE:
        op.add_column(table, sa.Column('deleted_at', sa.DateTime(), nullable=True))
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
        for table in sorted({*_NEWLY_SOFT_DELETABLE, *_UNIQUE_KEYS})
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
    for table in _NEWLY_SOFT_DELETABLE:
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_column('deleted_at')
