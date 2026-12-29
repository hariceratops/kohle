"""calendar codes

Renames `state_entries.state` to `calendar_entries.code` and rewrites every
stored Bundesland code `BY` to the ISO 3166-2 code `DE-BY`, in live and deleted
rows and in the audit trail.

Revision ID: b4d7a2c9e156
Revises: e6c1b8d4a357
Create Date: 2026-12-26 18:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b4d7a2c9e156'
down_revision: str | Sequence[str] | None = 'e6c1b8d4a357'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LAENDER = ('BB', 'BE', 'BW', 'BY', 'HB', 'HE', 'HH', 'MV', 'NI', 'NW', 'RP', 'SH', 'SL', 'SN', 'ST', 'TH')


def _create_index(table: str) -> None:
    name = 'uq_calendar_entry_effective_from' if table == 'calendar_entries' else 'uq_state_entry_effective_from'
    op.create_index(name, table, ['effective_from'], unique=True, sqlite_where=sa.text('deleted_at IS NULL'))


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_index('uq_state_entry_effective_from', table_name='state_entries')
    # Native renames, not batch mode: batch mode rebuilds the table from
    # reflection and is not relied on to keep the partial index's WHERE.
    op.rename_table('state_entries', 'calendar_entries')
    op.alter_column('calendar_entries', 'state', new_column_name='code')
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE calendar_entries SET code = 'DE-' || code"))
    _create_index('calendar_entries')
    conn.execute(sa.text("UPDATE operations SET entity_type = 'calendar_entries' WHERE entity_type = 'state_entries'"))
    conn.execute(
        sa.text(
            "UPDATE operations SET field = 'code', state = 'DE-' || state, after_state = 'DE-' || after_state "
            "WHERE entity_type = 'calendar_entries' AND field = 'state'"
        )
    )


def _refuse_if_unrepresentable() -> None:
    """The previous schema holds a bare Bundesland, so a `DE` or foreign code has no place in it."""
    conn = op.get_bind()
    stored = {row[0] for row in conn.execute(sa.text("SELECT code FROM calendar_entries"))}
    for column in ('state', 'after_state'):
        stored |= {
            row[0]
            for row in conn.execute(
                sa.text(
                    f"SELECT {column} FROM operations "
                    "WHERE entity_type = 'calendar_entries' AND field = 'code' AND "
                    f"{column} IS NOT NULL"
                )
            )
        }
    foreign = sorted(code for code in stored if code not in {f'DE-{land}' for land in _LAENDER})
    if foreign:
        raise RuntimeError(
            f"Refusing to downgrade: the workday calendar history holds {', '.join(foreign)}, and the "
            "previous schema holds a German Bundesland only.\n"
            "Back up kohle.db and note the history down first if you really mean to."
        )


def downgrade() -> None:
    """Downgrade schema."""
    _refuse_if_unrepresentable()
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE operations SET field = 'state', state = substr(state, 4), after_state = substr(after_state, 4) "
            "WHERE entity_type = 'calendar_entries' AND field = 'code'"
        )
    )
    conn.execute(sa.text("UPDATE operations SET entity_type = 'state_entries' WHERE entity_type = 'calendar_entries'"))
    op.drop_index('uq_calendar_entry_effective_from', table_name='calendar_entries')
    conn.execute(sa.text("UPDATE calendar_entries SET code = substr(code, 4)"))
    op.alter_column('calendar_entries', 'code', new_column_name='state')
    op.rename_table('calendar_entries', 'state_entries')
    _create_index('state_entries')
