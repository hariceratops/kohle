# kohle/infrastructure/uow.py
from collections.abc import Callable
from typing import Generic, TypeVar

from sqlalchemy.orm import Session

from kohle.core.result import Result
from kohle.db.connection import is_busy
from kohle.infrastructure.infra_errors import LedgerBusy
from kohle.infrastructure.transaction_context import DbTransactionContext

T = TypeVar("T")
E = TypeVar("E")


class DbTransaction(Generic[T, E]):
    # todo type of maker
    def __init__(self, session: Session):
        self.session: Session = session
        self.ctx = DbTransactionContext(self.session)

    def execute(self, use_case: Callable[[DbTransactionContext], Result[T, E]]) -> Result[T, E]:
        try:
            result = use_case(self.ctx)
            if result.is_ok:
                group = self.ctx.transaction_group
                if group is not None:
                    group.label = self.ctx.label
                    group.undoes_group_id = self.ctx.undoes_group_id
                    group.undoable = self.ctx.undoable
                for op in self.ctx.transaction_steps:
                    self.session.add(op)
                self.session.commit()
                return result
            else:
                self.session.rollback()
                return result

        except Exception as e:
            self.session.rollback()
            return Result.err(LedgerBusy() if is_busy(e) else e)
        finally:
            self.session.close()


class UnitOfWork(Generic[T, E]):
    # todo type of maker
    def __init__(self, session: Session):
        self._session = session

    def _run(self, fn: Callable[[DbTransactionContext], Result[T, E]]) -> Result[T, E]:
        tx = DbTransaction(self._session)
        return tx.execute(fn)

