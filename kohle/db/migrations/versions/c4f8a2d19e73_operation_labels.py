"""operation labels

Adds what undo needs from the audit trail: each group's `label`, the group it
reverted and whether it can be reverted at all, and each operation's
`after_state`. Existing groups come out not undoable, because their updates
recorded no before-values.

Revision ID: c4f8a2d19e73
Revises: a9d3c7e1b406
Create Date: 2026-11-29 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c4f8a2d19e73'
down_revision: str | Sequence[str] | None = 'a9d3c7e1b406'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Batch mode: SQLite cannot add a foreign key to an existing table.
    with op.batch_alter_table('operation_groups') as batch_op:
        batch_op.add_column(sa.Column('label', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('undoes_group_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('undoable', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.create_foreign_key('fk_operation_group_undoes', 'operation_groups', ['undoes_group_id'], ['id'])
    op.add_column('operations', sa.Column('after_state', sa.String(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # No refusal: the previous schema reads nothing that is dropped here.
    op.drop_column('operations', 'after_state')
    with op.batch_alter_table('operation_groups') as batch_op:
        batch_op.drop_constraint('fk_operation_group_undoes', type_='foreignkey')
        batch_op.drop_column('undoable')
        batch_op.drop_column('undoes_group_id')
        batch_op.drop_column('label')
