from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload, selectinload

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    DuplicateJournalEntry,
    DuplicateLineInEntry,
    JournalError,
)
from kohle.domain.models import JournalEntry, JournalLine, Unit, UnitKind
from kohle.infrastructure.crud import crud_create, crud_retrieve, crud_update
from kohle.infrastructure.infra_errors import check_if_unique_constraint_failed
from kohle.infrastructure.transaction_context import DbTransactionContext


@dataclass(frozen=True, slots=True)
class LineSpec:
    account_id: int
    unit_id: int
    quantity: Decimal
    unit_price: Decimal
    is_debit: bool
    cost: Decimal | None = None
    price_unit_id: int | None = None

    @property
    def value(self) -> Decimal:
        return self.cost if self.cost is not None else self.quantity * self.unit_price


@dataclass(frozen=True, slots=True)
class Counterparty:
    """Who the bank said the other side of a movement was.

    One value rather than two loose `str | None` parameters: the pair travels
    through the dataframe row, `post_entry`, this service and the rule matcher,
    and as separate arguments transposing name and iban type-checks and
    silently matches the wrong patterns against the wrong fields (design §3.2).
    """

    name: str | None
    iban: str | None


@crud_create
def add_journal_entry_service(
    ctx: DbTransactionContext,
    entry_date: date,
    reference: str,
    description: str,
    lines: Iterable[LineSpec],
    counterparty: Counterparty | None = None,
    reverses_entry_id: int | None = None,
) -> Result[JournalEntry, JournalError]:
    def op(session: Session) -> JournalEntry:
        entry = JournalEntry(
            reverses_entry_id=reverses_entry_id,
            entry_date=entry_date,
            reference=reference,
            description=description,
            counterparty_name=counterparty.name if counterparty else None,
            counterparty_iban=counterparty.iban if counterparty else None,
        )
        entry.lines = [
            JournalLine(
                account_id=line.account_id,
                unit_id=line.unit_id,
                quantity=line.quantity,
                unit_price=line.unit_price,
                cost=line.cost,
                price_unit_id=line.price_unit_id,
                is_debit=line.is_debit,
            )
            for line in lines
        ]
        session.add(entry)
        return entry

    return (
        ctx.run(op)
        .map_err(lambda err: (
            DuplicateJournalEntry(reference)
            if check_if_unique_constraint_failed(err, "journal_entries.reference")
            else DuplicateLineInEntry()
            if check_if_unique_constraint_failed(
                err,
                "journal_lines.entry_id, journal_lines.account_id, "
                "journal_lines.unit_id, journal_lines.is_debit",
            )
            else JournalError(str(err))
        ))
    )


@crud_retrieve
def entry_by_id_service(ctx: DbTransactionContext, entry_id: int) -> Result[JournalEntry, JournalError]:
    def op(session: Session) -> JournalEntry | None:
        return (
            session.query(JournalEntry)
            .options(selectinload(JournalEntry.lines))
            .filter(JournalEntry.id == entry_id)
            .one_or_none()
        )

    return (
        ctx.run(op)
        .map_err(lambda err: JournalError(str(err)))
        .and_then(lambda entry: Result.ok(entry) if entry is not None else Result.err(JournalError(f"Entry {entry_id} not found")))
    )


@crud_update
def set_entry_description_service(
    ctx: DbTransactionContext, entry_id: int, description: str
) -> Result[JournalEntry, JournalError]:
    def op(session: Session) -> JournalEntry | None:
        entry = session.get(JournalEntry, entry_id)
        if entry is not None:
            entry.description = description
        return entry

    return (
        ctx.run(op)
        .map_err(lambda err: JournalError(str(err)))
        .and_then(lambda entry: Result.ok(entry) if entry is not None else Result.err(JournalError(f"Entry {entry_id} not found")))
    )


@crud_retrieve
def entry_account_ids_service(
    ctx: DbTransactionContext, entry_ids: Iterable[int]
) -> Result[set[int], JournalError]:
    """The accounts the lines of these entries post to."""

    def op(session: Session) -> set[int]:
        rows = (
            session.query(JournalLine.account_id)
            .filter(JournalLine.entry_id.in_(list(entry_ids)))
            .distinct()
            .all()
        )
        return {row[0] for row in rows}

    return ctx.run(op).map_err(lambda err: JournalError(str(err)))


@crud_retrieve
def existing_references_service(
    ctx: DbTransactionContext, references: Iterable[str]
) -> Result[set[str], JournalError]:
    def op(session: Session) -> set[str]:
        rows = (
            session.query(JournalEntry.reference)
            .filter(JournalEntry.reference.in_(list(references)))
            .all()
        )
        return {row[0] for row in rows}

    return ctx.run(op).map_err(lambda err: JournalError(str(err)))


@crud_retrieve
def query_lines_by_period_service(
    ctx: DbTransactionContext, account_id: int, start_date: date, end_date: date
) -> Result[list[JournalLine], JournalError]:
    def op(session: Session) -> list[JournalLine]:
        return (
            session.query(JournalLine)
            # The unit of work closes the session before the caller sees these,
            # so anything the caller reads has to be loaded up front.
            .options(joinedload(JournalLine.entry), joinedload(JournalLine.unit), joinedload(JournalLine.price_unit))
            .join(JournalEntry, JournalLine.entry_id == JournalEntry.id)
            .filter(JournalLine.account_id == account_id)
            .filter(JournalEntry.entry_date.between(start_date, end_date))
            .order_by(JournalEntry.entry_date.asc())
            .all()
        )

    return ctx.run(op).map_err(lambda err: JournalError(str(err)))


@crud_retrieve
def account_lines_service(
    ctx: DbTransactionContext, account_ids: Iterable[int]
) -> Result[list[JournalLine], JournalError]:
    def op(session: Session) -> list[JournalLine]:
        return (
            session.query(JournalLine)
            # The unit of work closes the session before the caller sees these,
            # so anything the caller reads has to be loaded up front.
            .options(joinedload(JournalLine.entry), joinedload(JournalLine.unit))
            .join(JournalEntry, JournalLine.entry_id == JournalEntry.id)
            .filter(JournalLine.account_id.in_(list(account_ids)))
            # Load-bearing, not cosmetic: aggregate_by_unit's moving-average
            # cost fold is order-dependent and consumes this ordering as-is
            # (design §6.4). Changing it silently changes reported averages.
            .order_by(JournalEntry.entry_date.asc(), JournalLine.id.asc())
            .all()
        )

    return ctx.run(op).map_err(lambda err: JournalError(str(err)))


@crud_retrieve
def currency_lines_service(
    ctx: DbTransactionContext, base_identifier: str
) -> Result[list[JournalLine], JournalError]:
    """Every line, on any account, that is of a currency other than the base or
    is priced in one, in `account_lines_service`'s order. The base is passed in
    so this service names no currency."""

    def op(session: Session) -> list[JournalLine]:
        return (
            session.query(JournalLine)
            .options(joinedload(JournalLine.entry), joinedload(JournalLine.unit))
            .join(JournalEntry, JournalLine.entry_id == JournalEntry.id)
            .join(Unit, JournalLine.unit_id == Unit.id)
            .filter(
                or_(
                    (Unit.kind == UnitKind.currency) & (Unit.identifier != base_identifier),
                    JournalLine.price_unit_id.is_not(None),
                )
            )
            .order_by(JournalEntry.entry_date.asc(), JournalLine.id.asc())
            .all()
        )

    return ctx.run(op).map_err(lambda err: JournalError(str(err)))
