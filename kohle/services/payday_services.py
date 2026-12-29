from datetime import date

from sqlalchemy.orm import Session, joinedload

from kohle.core.result import Result
from kohle.domain.domain_errors import PaydayError, PaydayWriteError
from kohle.domain.models import PaydayEntry
from kohle.infrastructure.crud import crud_create, crud_retrieve, crud_update
from kohle.infrastructure.transaction_context import DbTransactionContext


@crud_retrieve
def list_payday_entries_service(ctx: DbTransactionContext) -> Result[list[PaydayEntry], PaydayError]:
    def op(session: Session) -> list[PaydayEntry]:
        # The unit of work closes the session before the CLI reads, so the
        # account name is loaded up front.
        return (
            session.query(PaydayEntry)
            .options(joinedload(PaydayEntry.account))
            .order_by(PaydayEntry.effective_from)
            .all()
        )

    return ctx.run(op).map_err(lambda err: PaydayError(str(err)))


@crud_create
def _create_payday_entry_service(
    ctx: DbTransactionContext, effective_from: date, rule: str, employer: str | None,
    account_id: int | None,
) -> Result[PaydayEntry, PaydayError]:
    def op(session: Session) -> PaydayEntry:
        entry = PaydayEntry(effective_from=effective_from, rule=rule, employer=employer, account_id=account_id)
        session.add(entry)
        return entry

    return ctx.run(op).map_err(lambda err: PaydayError(str(err)))


@crud_update
def _update_payday_entry_service(
    ctx: DbTransactionContext, entry_id: int, rule: str, employer: str | None, account_id: int | None
) -> Result[PaydayEntry, PaydayError]:
    def op(session: Session) -> PaydayEntry:
        entry = session.get_one(PaydayEntry, entry_id)
        entry.rule = rule
        entry.employer = employer
        entry.account_id = account_id
        return entry

    return ctx.run(op).map_err(lambda err: PaydayError(str(err)))


def put_payday_entry_service(
    ctx: DbTransactionContext, effective_from: date, rule: str, employer: str | None, account_id: int | None
) -> Result[PaydayEntry, PaydayWriteError]:
    """Create the entry for `effective_from`, or replace its rule, employer and account.
    The same columns write nothing, so a replay leaves no OperationGroup."""
    listed = list_payday_entries_service(ctx)
    if listed.is_err:
        return Result.err(listed.unwrap_err())
    existing = next((e for e in listed.unwrap() if e.effective_from == effective_from), None)
    if existing is None:
        return _create_payday_entry_service(ctx, effective_from, rule, employer, account_id)
    if (existing.rule, existing.employer, existing.account_id) == (rule, employer, account_id):
        return Result.ok(existing)
    return _update_payday_entry_service(ctx, existing.id, rule, employer, account_id)
