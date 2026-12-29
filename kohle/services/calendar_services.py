from datetime import date

from sqlalchemy.orm import Session

from kohle.core.result import Result
from kohle.domain.domain_errors import CalendarError
from kohle.domain.models import CalendarEntry
from kohle.infrastructure.crud import crud_create, crud_retrieve, crud_update
from kohle.infrastructure.transaction_context import DbTransactionContext


@crud_retrieve
def list_calendar_entries_service(ctx: DbTransactionContext) -> Result[list[CalendarEntry], CalendarError]:
    def op(session: Session) -> list[CalendarEntry]:
        return session.query(CalendarEntry).order_by(CalendarEntry.effective_from).all()

    return ctx.run(op).map_err(lambda err: CalendarError(str(err)))


@crud_create
def _create_calendar_entry_service(
    ctx: DbTransactionContext, effective_from: date, code: str
) -> Result[CalendarEntry, CalendarError]:
    def op(session: Session) -> CalendarEntry:
        entry = CalendarEntry(effective_from=effective_from, code=code)
        session.add(entry)
        return entry

    return ctx.run(op).map_err(lambda err: CalendarError(str(err)))


@crud_update
def _update_calendar_entry_service(
    ctx: DbTransactionContext, entry_id: int, code: str
) -> Result[CalendarEntry, CalendarError]:
    def op(session: Session) -> CalendarEntry:
        entry = session.get_one(CalendarEntry, entry_id)
        entry.code = code
        return entry

    return ctx.run(op).map_err(lambda err: CalendarError(str(err)))


def put_calendar_entry_service(
    ctx: DbTransactionContext, effective_from: date, code: str
) -> Result[CalendarEntry, CalendarError]:
    """Create the entry for `effective_from`, or replace its code. The same
    code writes nothing, so a replay leaves no OperationGroup."""
    listed = list_calendar_entries_service(ctx)
    if listed.is_err:
        return Result.err(listed.unwrap_err())
    existing = next((e for e in listed.unwrap() if e.effective_from == effective_from), None)
    if existing is None:
        return _create_calendar_entry_service(ctx, effective_from, code)
    if existing.code == code:
        return Result.ok(existing)
    return _update_calendar_entry_service(ctx, existing.id, code)
