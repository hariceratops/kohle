from collections.abc import Callable
from typing import TypeVar

from sqlalchemy import event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, UOWTransaction

from kohle.core.result import Result
from kohle.domain.models import Operation, OperationGroup
from kohle.db.connection import is_busy
from kohle.infrastructure.infra_errors import InfrastructureError, LedgerBusy, UniqueViolation

T = TypeVar("T")

# The session.info key the flush listener finds the transaction's context by.
_CTX = "kohle.transaction_context"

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

    def record_transaction_step(self, op: Operation):
        # The group is created here rather than in __init__ so a use case that
        # writes nothing leaves no group behind, and consecutive writes get
        # consecutive group ids with no gaps from intervening reads.
        if self.transaction_group is None:
            self.transaction_group = OperationGroup()
            self.session.add(self.transaction_group)
            self.session.flush()
        op.group_id = self.transaction_group.id
        self.transaction_steps.append(op)

    def run(self, op: Callable[[Session], T]) -> Result[T, InfrastructureError | LedgerBusy]:
        try:
            value = op(self.session)
            self.session.flush()
            return Result.ok(value)

        except IntegrityError as e:
            constraint = getattr(e.orig, "args", [None])[0] or str(e)
            return Result.err(UniqueViolation(constraint=constraint))

        except Exception as e:
            return Result.err(LedgerBusy() if is_busy(e) else InfrastructureError(str(e)))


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
