"""What both frontends say, defined once so a sentence changes in one place."""

from datetime import UTC, date
from decimal import Decimal
from typing import assert_never

from kohle.use_cases.budgeting import BudgetRow
from kohle.use_cases.edits import Edited
from kohle.use_cases.operations import GroupView, Reverted
from kohle.use_cases.prices import Fresh, NoClose, Stale
from kohle.use_cases.reporting import EstimateSummary, ValuedRow

OWN_ACCOUNTS = "Own accounts"
RECEIVABLES = "Receivables (People)"
NO_PLUGINS = "No plugins found"
NO_SPENDING = "No spending in this range"


def market_status(row: ValuedRow) -> str | None:
    match row.status:
        case Fresh():
            return "fresh"
        case Stale(c):
            return f"stale ({c.price_date.isoformat()})"
        case NoClose():
            return "no price (at cost)"
        case None:
            return None
        case _:
            assert_never(row.status)


def estimates_line(summary: EstimateSummary) -> str:
    if summary.estimated == 0:
        return f"0 of {summary.holdings} holdings estimated"
    return (
        f"{summary.estimated} of {summary.holdings} holdings estimated "
        f"({summary.stale} stale, {summary.no_price} at cost)"
    )


def budget_note(row: BudgetRow) -> str | None:
    return ", ".join(
        ([*(["over"] if row.is_over else []), *(["short"] if row.period.short else [])])
        + ([f"partial day {row.day} of {row.period.days}"] if row.day is not None else [])
    ) or None


def import_done_text(count: int) -> str:
    return f"Import succeeded, {count} entries imported"


def group_time(group: GroupView) -> str:
    return group.created_at.replace(tzinfo=UTC).astimezone().strftime("%Y-%m-%d %H:%M")


def undo_status(group: GroupView) -> str:
    if not group.undoable:
        return "not undoable"
    return "" if group.undone_by is None else f"undone by {group.undone_by}"


def reverted_text(reverted: Reverted) -> str:
    verb = "Redid" if reverted.redo else "Undid"
    return f"{verb} group {reverted.base_group_id}: {reverted.label}"


def renamed_account_text(edited: Edited[str]) -> str:
    if not edited.changed:
        return f"Account {edited.after} already has that name; nothing changed"
    return f"Renamed account {edited.before} to {edited.after}"


def set_iban_text(account: str, edited: Edited[str | None]) -> str:
    if not edited.changed:
        held = "has no IBAN" if edited.after is None else "already has that IBAN"
        return f"{account} {held}; nothing changed"
    if edited.after is None:
        return f"Cleared the IBAN of {account}"
    return f"Set the IBAN of {account} to {edited.after}"


def moved_account_text(account: str, parent: str | None, changed: bool) -> str:
    """`parent` is the new parent's name, or `None` for the top level."""
    place = "to the top level" if parent is None else f"under {parent}"
    if not changed:
        held = "at the top level" if parent is None else place
        return f"{account} is already {held}; nothing changed"
    return f"Moved {account} {place}"


def set_description_text(entry_id: int, edited: Edited[str]) -> str:
    if not edited.changed:
        return f"Entry {entry_id} already has that description; nothing changed"
    return f"Set the description of entry {entry_id}"


def share_text(share: Decimal | None) -> str | None:
    return None if share is None else f"{share * 100:.1f}%"


def net_spending_text(total: Decimal, start: date, end: date) -> str:
    return f"Net spending {total:.2f}, {start.isoformat()} to {end.isoformat()}"
