from collections.abc import Callable
from datetime import date as date_type
from decimal import Decimal
from pathlib import Path

import pytest
from click.testing import CliRunner
from click.testing import Result as CliResult
from sqlalchemy import create_engine, event, insert, inspect, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import kohle.app.cli.cli as cli_module
from kohle.app.cli.cli import cli
from kohle.db.connection import base
from kohle.domain.models import (
    START,
    AccountType,
    CalendarEntry,
    JournalLine,
    Operation,
    OperationGroup,
    PaydayEntry,
    SamplingRuleList,
)
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import DbTransaction
from kohle.infrastructure.value_codec import encode_value
from kohle.plugin.importer_plugin import CashRow
from kohle.use_cases.accounts import PEOPLE_ROOT, AddAccount


@event.listens_for(SamplingRuleList.__table__, "after_create")
def _seed_default_sampling_rules(target, connection, **kw) -> None:
    """Mirror the migration's unconditional seed: every ledger at head has a
    rule list, and tests build their schema from `base.metadata`. Fires on
    every create_all, so no test builds a schema without it (design §18.1).
    The literal is restated here as a spec value, not imported."""
    connection.execute(insert(target).values(rules="mid-month: day 15"))


@pytest.fixture(autouse=True)
def _no_real_user_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep every test off the developer's real ledger and config files.

    A test that forgets to inject a factory gets "no ledger at ..." instead of
    touching the per-user path.
    """
    monkeypatch.setenv("KOHLE_DB", str(tmp_path / "no-ledger" / "kohle.db"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


class _FlushLog:
    """What one transaction's flushes wrote, observed independently of the
    production capture: before-values are read from the database rows."""

    def __init__(self, ctx: DbTransactionContext) -> None:
        self.ctx = ctx
        self.new: list[tuple[tuple[str, int], tuple[str, int] | None]] = []
        self.owners: dict[tuple[str, int], tuple[str, int] | None] = {}
        self.changed: dict[tuple[str, int, str], tuple[object, object]] = {}
        self.deleted: list[tuple[str, int]] = []
        self.recorded: list[tuple[str, int, str, str | None, str | None, str | None]] = []

    @staticmethod
    def _written(rows) -> list:
        return [row for row in rows if not isinstance(row, (Operation, OperationGroup))]

    @staticmethod
    def _owner(row) -> tuple[str, int] | None:
        return ("journal_entries", row.entry_id) if isinstance(row, JournalLine) else None

    def before_flush(self, session: Session, flush_context, instances) -> None:
        for row in self._written(session.dirty):
            table = type(row).__table__
            state = inspect(row)
            for attr in state.mapper.column_attrs:
                history = state.attrs[attr.key].history
                if not history.has_changes():
                    continue
                stored = session.connection().execute(
                    select(attr.columns[0]).where(table.c.id == row.id)
                ).scalar_one()
                key = (table.name, row.id, attr.key)
                first = self.changed[key][0] if key in self.changed else stored
                self.changed[key] = (first, history.added[0])
                self.owners[(table.name, row.id)] = self._owner(row)
        self.deleted += [(row.__tablename__, row.id) for row in self._written(session.deleted)]

    def after_flush(self, session: Session, flush_context) -> None:
        # New rows have their ids only once flushed.
        self.new += [((row.__tablename__, row.id), self._owner(row)) for row in self._written(session.new)]

    def before_commit(self, session: Session) -> None:
        # Copied here: commit may expire the operations.
        self.recorded = [
            (op.entity_type, op.entity_id, op.action, op.field, op.state, op.after_state)
            for op in self.ctx.transaction_steps
        ]

    def violations(self) -> list[str]:
        rows_by_action: dict[str, set[tuple[str, int]]] = {}
        updates: dict[tuple[str, int, str | None], list[tuple[str | None, str | None]]] = {}
        for table, row_id, action, field, state, after_state in self.recorded:
            rows_by_action.setdefault(action, set()).add((table, row_id))
            if action == "update":
                updates.setdefault((table, row_id, field), []).append((state, after_state))
        created = rows_by_action.get("create", set())
        removed = rows_by_action.get("delete", set()) | rows_by_action.get("restore", set())

        found = [f"physical delete of {row}" for row in self.deleted]
        found += [
            f"no create recorded for {row}"
            for row, owner in self.new
            if row not in created and owner not in created
        ]
        for (table, row_id, column), (before, after) in self.changed.items():
            row = (table, row_id)
            if column == "deleted_at":
                if row not in removed and self.owners[row] not in removed:
                    found.append(f"no delete or restore recorded for {row}")
                continue
            ops = updates.get((table, row_id, column))
            if ops is None:
                if before != after:
                    found.append(f"no update recorded for {row} {column}: {before!r} -> {after!r}")
            elif (ops[0][0], ops[-1][1]) != (encode_value(before), encode_value(after)):
                found.append(
                    f"wrong values recorded for {row} {column}: {(ops[0][0], ops[-1][1])}, "
                    f"wrote {(encode_value(before), encode_value(after))}"
                )
        return found


@pytest.fixture(autouse=True)
def write_guard(monkeypatch: pytest.MonkeyPatch):
    """Write guard (design undo-delete-edit §13.2): every row a transaction
    commits is recorded with its before-values, under a labelled group.
    Violations are asserted at teardown, because an assertion inside `execute`
    becomes an `Err`, or a CLI exit code, a test may ignore."""
    violations: list[str] = []
    execute = DbTransaction.execute

    def checked(self, use_case):
        log = _FlushLog(self.ctx)
        hooks = [("before_flush", log.before_flush), ("after_flush", log.after_flush),
                 ("before_commit", log.before_commit)]
        for name, hook in hooks:
            event.listen(self.session, name, hook)
        try:
            result = execute(self, use_case)
        finally:
            for name, hook in hooks:
                event.remove(self.session, name, hook)
        if result.is_ok:
            violations.extend(f"{use_case.__qualname__}: {v}" for v in log.violations())
            if self.ctx.transaction_group is not None and not self.ctx.label:
                violations.append(f"{use_case.__qualname__}: committed a group with no label")
        return result

    monkeypatch.setattr(DbTransaction, "execute", checked)
    yield violations
    assert not violations, "\n".join(violations)


@pytest.fixture
def pin_today(monkeypatch: pytest.MonkeyPatch) -> Callable[[date_type], None]:
    """Make the CLI's `date.today()` return a fixed day; no code below the CLI reads the clock."""

    def pin(pinned: date_type) -> None:
        class PinnedDate(date_type):
            @classmethod
            def today(cls) -> "PinnedDate":
                return cls(pinned.year, pinned.month, pinned.day)

        monkeypatch.setattr("kohle.app.cli.cli.date", PinnedDate)

    return pin


@pytest.fixture
def write_config(tmp_path: Path):
    """Write `$XDG_CONFIG_HOME/kohle/config.toml`; return the file's path."""

    def write(content: str) -> Path:
        config = tmp_path / "xdg-config" / "kohle" / "config.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(content)
        return config

    return write


@pytest.fixture
def write_init_toml(tmp_path: Path):
    """Write `$XDG_CONFIG_HOME/kohle/init.toml`; return the file's path."""

    def write(content: str) -> Path:
        rc = tmp_path / "xdg-config" / "kohle" / "init.toml"
        rc.parent.mkdir(parents=True, exist_ok=True)
        rc.write_text(content)
        return rc

    return write


@pytest.fixture
def run_init() -> Callable[[], CliResult]:
    """Run `kohle-cli init` with no injected factory, against `KOHLE_DB`."""
    return lambda: CliRunner().invoke(cli, ["init"])


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(
        bind=engine,
        expire_on_commit=False
    )
    sess: Session = SessionLocal()
    try:
        yield sess
    finally:
        sess.close()
        base.metadata.drop_all(bind=engine)


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(
        bind=engine,
        expire_on_commit=False
    )
    base.metadata.create_all(bind=engine)
    yield SessionLocal
    base.metadata.drop_all(bind=engine)


@pytest.fixture
def start_state(session: Session) -> CalendarEntry:
    """Opt-in: a ledger with no `start` entry is legitimate, and its refusal
    must be testable (design §18.1)."""
    entry = CalendarEntry(effective_from=START, code="DE-BY")
    session.add(entry)
    session.commit()
    return entry


@pytest.fixture
def start_payday(session: Session) -> PaydayEntry:
    """Opt-in: a new ledger has no payday (design §6.3), so a test that
    expects salary rows records one first."""
    entry = PaydayEntry(effective_from=START, rule="last workday")
    session.add(entry)
    session.commit()
    return entry


@pytest.fixture
def people_root(session: Session):
    """Seed the `People` root account.

    The real migration (dev/design/expense-splitting.md §3.1, §10.1) seeds
    this row directly with an INSERT; tests build the schema from
    `base.metadata` instead of running Alembic, so the row does not exist
    unless a test asks for it. Every splitting test needs this fixture — its
    absence surfaces as an `AccountNotFoundError` from a use case that looks
    correct (design §3.2).
    """
    return AddAccount(session).execute(PEOPLE_ROOT, AccountType.asset).unwrap()


@pytest.fixture
def cash_rows():
    """Build what a conformant importer plugin returns.

    References are numbered by position ("r1", "r2", ...) unless a row names
    one, so two builds of the same list dedup against each other.
    """

    def build(rows: list[dict]) -> list[CashRow]:
        return [
            CashRow(
                entry_date=row["date"],
                reference=row.get("reference", f"r{position}"),
                description=row["description"],
                amount=Decimal(str(row["amount"])),
                counterparty_name=row["counterparty_name"],
                counterparty_iban=row["counterparty_iban"],
            )
            for position, row in enumerate(rows, start=1)
        ]

    return build


@pytest.fixture
def statement_row():
    """One statement row, with counterparty fields defaulted but overridable."""

    def build(
        day: date_type,
        amount: float,
        description: str,
        counterparty_name: str | None = None,
        counterparty_iban: str | None = None,
        reference: str | None = None,
    ) -> dict:
        row = {
            "date": day,
            "amount": amount,
            "description": description,
            "counterparty_name": counterparty_name,
            "counterparty_iban": counterparty_iban,
        }
        if reference is not None:
            row["reference"] = reference
        return row

    return build


# Temporary, removed with the old-name hints at the January rollout (design §9.2).
def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "old_command_names: the test invokes old command names on purpose"
    )


@pytest.fixture(autouse=True)
def _old_command_names_fail_the_test(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that invokes an old name fails at that call, even when it throws
    the result away or never checks the exit code."""
    if request.node.get_closest_marker("old_command_names"):
        return
    real = cli_module._old_name_error

    def guarded(name: str):
        refusal = real(name)
        if refusal is not None:
            pytest.fail(f"invoked the old command name {name!r}: {refusal.message}", pytrace=False)
        return refusal

    monkeypatch.setattr(cli_module, "_old_name_error", guarded)
