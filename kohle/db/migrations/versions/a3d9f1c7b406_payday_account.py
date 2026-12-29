"""payday account

Adds a nullable `account_id` foreign key to `payday_entries`: the income
account whose credits are that entry's observed paydays. Existing entries
stay rule-only (NULL). No operation group is written.

SQLite cannot add a foreign key with ALTER, so batch mode rebuilds the table.
The rebuild is not relied on to keep the partial unique index's WHERE, so the
index is dropped first and recreated after.

The downgrade refuses while any entry, live or soft-deleted, has an account,
or while the audit trail holds an `account_id` operation: undoing a cleared
account on the old schema would write a column that does not exist.

Revision ID: a3d9f1c7b406
Revises: d2f8b6a4c391
Create Date: 2026-12-27 10:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3d9f1c7b406'
down_revision: str | Sequence[str] | None = 'd2f8b6a4c391'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_index() -> None:
    op.create_index(
        'uq_payday_entry_effective_from',
        'payday_entries',
        ['effective_from'],
        unique=True,
        sqlite_where=sa.text('deleted_at IS NULL'),
    )


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_index('uq_payday_entry_effective_from', table_name='payday_entries')
    with op.batch_alter_table('payday_entries') as batch_op:
        batch_op.add_column(sa.Column('account_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_payday_entry_account', 'accounts', ['account_id'], ['id'])
    _create_index()


def _refuse_if_unrepresentable() -> None:
    conn = op.get_bind()
    held = conn.execute(sa.text("SELECT COUNT(*) FROM payday_entries WHERE account_id IS NOT NULL")).scalar() or 0
    trail = conn.execute(
        sa.text("SELECT COUNT(*) FROM operations WHERE entity_type = 'payday_entries' AND field = 'account_id'")
    ).scalar() or 0
    if held or trail:
        raise RuntimeError(
            f"Refusing to downgrade: {held} payday entr(ies) name a salary account and {trail} audit "
            "operation(s) touch one, and the previous schema has nowhere to hold them.\n"
            "Back up kohle.db and note the salary account down first if you really mean to."
        )


def downgrade() -> None:
    """Downgrade schema."""
    _refuse_if_unrepresentable()
    op.drop_index('uq_payday_entry_effective_from', table_name='payday_entries')
    with op.batch_alter_table('payday_entries') as batch_op:
        batch_op.drop_constraint('fk_payday_entry_account', type_='foreignkey')
        batch_op.drop_column('account_id')
    _create_index()
