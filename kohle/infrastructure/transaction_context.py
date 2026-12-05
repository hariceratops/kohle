from collections.abc import Callable
from typing import TypeVar

from sqlalchemy import event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import ORMExecuteState, Session, UOWTransaction, with_loader_criteria

from kohle.core.result import Result
from kohle.domain.models import Operation, OperationGroup, SoftDeletable
from kohle.db.connection import is_busy
from kohle.infrastructure.infra_errors import InfrastructureError, LedgerBusy, UniqueViolation

T = TypeVar("T")

# The session.info key the flush listener finds the transaction's context by.
_CTX = "kohle.transaction_context"
# Set in session.info while a service runs, which is when reads see live rows only.
_IN_RUN = "kohle.in_run"

class DbTransactionContext:
    def __init__(self, session: Session):
        self.session = session
        self.transaction_group: OperationGroup | None = None
        self.transaction_steps: list[Operation] = []
        # Copied onto the group at commit rather than when it is created: the
        # group is created lazily, and a label may depend on the outcome.
        self.label: str | None = None
        self.undoes_group_id: int | None = None
        self.undoable: bool = True
        # (table, row id) -> column -> (before, after), not yet recorded.
        self._changes: dict[tuple[str, int], dict[str, tuple[object, object]]] = {}
        session.info[_CTX] = self

    def note_change(self, row, column: str, before: object, after: object) -> None:
        columns = self._changes.setdefault((row.__tablename__, row.id), {})
        # A column flushed twice keeps the value it had before the first.
        first = columns[column][0] if column in columns else before
        columns[column] = (first, after)

    def take_changes(self, row) -> dict[str, tuple[object, object]]:
        """Remove and return the row's changes, without the columns that ended
        up where they started."""
        columns = self._changes.pop((row.__tablename__, row.id), {})
        return {column: (before, after) for column, (before, after) in columns.items() if before != after}

    def ensure_group(self) -> OperationGroup:
        # The group is created on the first write rather than in __init__ so a
        # use case that writes nothing leaves no group behind, and consecutive
        # writes get consecutive group ids with no gaps from intervening reads.
        if self.transaction_group is None:
            self.transaction_group = OperationGroup()
            self.session.add(self.transaction_group)
            self.session.flush()
        return self.transaction_group

    def record_transaction_step(self, op: Operation):
        op.group_id = self.ensure_group().id
        self.transaction_steps.append(op)

    def run(self, op: Callable[[Session], T]) -> Result[T, InfrastructureError | LedgerBusy]:
        self.session.info[_IN_RUN] = True
        try:
            value = op(self.session)
            self.session.flush()
            return Result.ok(value)

        except IntegrityError as e:
            constraint = getattr(e.orig, "args", [None])[0] or str(e)
            return Result.err(UniqueViolation(constraint=constraint))

        except Exception as e:
            return Result.err(LedgerBusy() if is_busy(e) else InfrastructureError(str(e)))

        finally:
            del self.session.info[_IN_RUN]


# Every ORM select a service makes leaves soft-deleted rows out, unless it asks
# for them with the include_deleted execution option. Scoped to services so that
# a raw session still sees every row. A bare `exists()` is not reached by the
# criteria and has to filter for itself. Relationship loads are skipped here
# because they inherit the criteria, or their absence, from the parent's query.
@event.listens_for(Session, "do_orm_execute")
def _live_rows_only(state: ORMExecuteState) -> None:
    if (
        state.is_select
        and not state.is_column_load
        and not state.is_relationship_load
        and state.session.info.get(_IN_RUN)
        and not state.execution_options.get("include_deleted", False)
    ):
        state.statement = state.statement.options(
            with_loader_criteria(SoftDeletable, lambda cls: cls.deleted_at.is_(None), include_aliases=True)
        )


# A flush resets attribute history, and any query may autoflush, so the
# before-values are read here, just before each flush.
@event.listens_for(Session, "before_flush")
def _capture_changes(session: Session, flush_context: UOWTransaction, instances: object) -> None:
    ctx = session.info.get(_CTX)
    if ctx is None:
        return
    for row in session.dirty:
        if isinstance(row, (Operation, OperationGroup)):
            continue
        state = inspect(row)
        for attr in state.mapper.column_attrs:
            history = state.attrs[attr.key].history
            if history.has_changes():
                # No old value: the row was inserted in this transaction without
                # this column, which has no default, so the database holds NULL.
                before = history.deleted[0] if history.deleted else None
                ctx.note_change(row, attr.key, before, history.added[0])
