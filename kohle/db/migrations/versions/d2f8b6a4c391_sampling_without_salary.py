"""sampling without salary

The `salary` sample now comes from the payday history, so the sampling list
loses its `salary:` items. On an existing ledger the current list's single
`salary:` rule becomes the `start` payday entry; a rule that does not parse,
two or more `salary:` items, or an existing live `start` entry mean no entry
is made. A new ledger (`config.attributes["new_ledger"]`, set by the ledger
builder) gets no entry: its seeded `salary: last workday` is not the user's.
Every stored list, soft-deleted rows included, is stripped, so that undo and
redo never expose a list the parser refuses; a list left empty becomes
`mid-month: day 15`.

This script imports `parse_recurrence` and `render_recurrence`: "can be read as
a payday rule" means the payday parser accepts it, and a frozen copy of the
grammar would be a second grammar that can disagree with the first.

No operation group is written for the converted entry, so it cannot be
undone, only replaced by `payday set --from start`.

The downgrade appends `salary: <start rule>` to the current list and keeps the
payday entries. Not restored: the `salary:` items stripped from older rows;
dated payday entries (185's list is undated, so its salary rows follow the
`start` rule only); a salary-only list's exact text (it comes back as
`mid-month: day 15; salary: ...`); and a new ledger's seeded
`salary: last workday` (with no payday entry nothing is appended).

Revision ID: d2f8b6a4c391
Revises: c9e3a5f1b872
Create Date: 2026-12-26 20:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = 'd2f8b6a4c391'
down_revision: str | Sequence[str] | None = 'c9e3a5f1b872'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_START = '0001-01-01'
_EMPTY_LIST = "mid-month: day 15"


def _items(text: str) -> list[tuple[str, str]]:
    """(role, rule text) per non-blank item; an item with no colon has its whole text as role."""
    out: list[tuple[str, str]] = []
    for item in text.split(";"):
        if not item.strip():
            continue
        role, _, rule = item.partition(":")
        out.append((role.strip(), rule.strip()))
    return out


def _convert(conn: sa.Connection) -> None:
    from kohle.use_cases.recurrence import parse_recurrence, render_recurrence

    current = conn.execute(
        sa.text("SELECT rules FROM sampling_rule_lists WHERE deleted_at IS NULL ORDER BY id DESC LIMIT 1")
    ).scalar()
    if current is None:
        return
    salary = [rule for role, rule in _items(current) if role == "salary"]
    if len(salary) != 1:
        return
    parsed = parse_recurrence(salary[0])
    if parsed.is_err:
        return
    has_start = conn.execute(
        sa.text("SELECT 1 FROM payday_entries WHERE effective_from = :start AND deleted_at IS NULL"),
        {"start": _START},
    ).first()
    if has_start is not None:
        return
    conn.execute(
        sa.text("INSERT INTO payday_entries (effective_from, rule, employer) VALUES (:start, :rule, NULL)"),
        {"start": _START, "rule": render_recurrence(parsed.unwrap())},
    )


def upgrade() -> None:
    """Upgrade schema."""
    conn = op.get_bind()
    if not context.config.attributes.get("new_ledger", False):
        _convert(conn)
    for row_id, rules in conn.execute(sa.text("SELECT id, rules FROM sampling_rule_lists")).fetchall():
        kept = [item.strip() for item in rules.split(";") if item.strip() and item.partition(":")[0].strip() != "salary"]
        conn.execute(
            sa.text("UPDATE sampling_rule_lists SET rules = :rules WHERE id = :id"),
            {"rules": "; ".join(kept) or _EMPTY_LIST, "id": row_id},
        )


def downgrade() -> None:
    """Downgrade schema."""
    conn = op.get_bind()
    start_rule = conn.execute(
        sa.text("SELECT rule FROM payday_entries WHERE effective_from = :start AND deleted_at IS NULL"),
        {"start": _START},
    ).scalar()
    if start_rule is None:
        return
    current = conn.execute(
        sa.text("SELECT id, rules FROM sampling_rule_lists WHERE deleted_at IS NULL ORDER BY id DESC LIMIT 1")
    ).first()
    if current is None:
        return
    conn.execute(
        sa.text("UPDATE sampling_rule_lists SET rules = :rules WHERE id = :id"),
        {"rules": f"{current[1]}; salary: {start_rule}", "id": current[0]},
    )
