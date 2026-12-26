"""payday entries

Adds `payday_entries`: the dated rule payday follows, shaped like
`calendar_entries`.

Revision ID: c9e3a5f1b872
Revises: b4d7a2c9e156
Create Date: 2026-12-26 19:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c9e3a5f1b872'
down_revision: str | Sequence[str] | None = 'b4d7a2c9e156'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'payday_entries',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=False),
        sa.Column('rule', sa.String(), nullable=False),
        sa.Column('employer', sa.String(), nullable=True),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'uq_payday_entry_effective_from',
        'payday_entries',
        ['effective_from'],
        unique=True,
        sqlite_where=sa.text('deleted_at IS NULL'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    conn = op.get_bind()
    if conn.execute(sa.text('SELECT 1 FROM payday_entries LIMIT 1')).first() is not None:
        raise RuntimeError(
            "Refusing to downgrade: payday_entries holds payday history, and the previous schema has "
            "nowhere to hold it.\n"
            "Back up kohle.db and note the history down first if you really mean to."
        )
    op.drop_index('uq_payday_entry_effective_from', table_name='payday_entries')
    op.drop_table('payday_entries')
