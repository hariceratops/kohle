from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    false,
    text,
)
from sqlalchemy import Enum as SqlEnum
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from kohle.db.connection import base

BASE_CURRENCY = "EUR"

# Quantities span cash (2dp) and fractional units of securities and gold, so the
# scale is set by the latter.
QUANTITY = Numeric(20, 8)


class RegisteredBase(DeclarativeBase):
    __abstract__ = True


class SoftDeletable:
    # No row is ever physically deleted: undo needs the old row to restore it.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Archivable(SoftDeletable):
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


def _live_unique(name: str, *columns: str) -> Index:
    # Unique among live rows only: a soft-deleted row keeps its key and must not
    # stop a new row from taking it.
    return Index(name, *columns, unique=True, sqlite_where=text("deleted_at IS NULL"))


class OperationGroup(base):
    __tablename__ = "operation_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    # What the use case did, for people. NULL only on groups recorded before
    # labels existed. Never parsed: the operations are the data.
    label: Mapped[str | None] = mapped_column(String, nullable=True)
    # The group this one reverted. Not unique: undo, redo, undo again gives two
    # undos of the same group.
    undoes_group_id: Mapped[int | None] = mapped_column(
        ForeignKey("operation_groups.id", name="fk_operation_group_undoes"), nullable=True
    )
    # False for init's group and, through the server default the migration
    # applies, for every group recorded before before-values were kept. Separate
    # from `label` because init is labelled and still cannot be undone.
    undoable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=false())

    operations: Mapped[list["Operation"]] = relationship("Operation", order_by="Operation.id")


class Operation(base):
    __tablename__ = "operations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[int] = mapped_column(Integer, ForeignKey("operation_groups.id"), nullable=False)
    entity_type: Mapped[str] = mapped_column(String, nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    field: Mapped[str | None] = mapped_column(String, nullable=True)
    state: Mapped[str | None] = mapped_column(String, nullable=True)
    after_state: Mapped[str | None] = mapped_column(String, nullable=True)

    def __eq__(self, other) -> bool:
        return self.group_id == other.group_id and \
               self.entity_type == other.entity_type and \
               self.entity_id == other.entity_id and \
               self.action == other.action and \
               self.field == other.field and \
               self.state == other.state and \
               self.after_state == other.after_state


class AccountType(Enum):
    asset = "asset"
    liability = "liability"
    income = "income"
    expense = "expense"


class UnitKind(Enum):
    currency = "currency"
    security = "security"
    commodity = "commodity"


class Unit(base, Archivable):
    """What a quantity is denominated in: EUR, an ISIN, grams of gold."""

    __tablename__ = "units"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[UnitKind] = mapped_column(SqlEnum(UnitKind), nullable=False)
    identifier: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        _live_unique("uq_unit_identifier", "identifier"),
    )

    def __eq__(self, other) -> bool:
        return isinstance(other, Unit) and self.id == other.id and self.identifier == other.identifier

    def __repr__(self) -> str:
        return f"<Unit(id={self.id}, identifier={self.identifier}, kind={self.kind})>"


class Account(base, Archivable):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    type: Mapped[AccountType] = mapped_column(SqlEnum(AccountType), nullable=False)
    iban: Mapped[str | None] = mapped_column(String, nullable=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    parent: Mapped["Account | None"] = relationship("Account", remote_side=[id], back_populates="children")
    children: Mapped[list["Account"]] = relationship("Account", back_populates="parent")

    # Globally unique rather than unique-per-parent: lookup is by bare name, and
    # a (name, parent_id) constraint would not constrain roots at all, since SQL
    # treats NULL parents as distinct. Scoping names to their parent needs
    # qualified paths (Assets:Checking:Holiday) to look up by.
    __table_args__ = (
        _live_unique("uq_account_name", "name"),
        _live_unique("uq_account_iban", "iban"),
    )

    def __eq__(self, other) -> bool:
        return isinstance(other, Account) and self.id == other.id and self.name == other.name and self.iban == other.iban

    def __repr__(self) -> str:
        return f"<Account(id={self.id}, name={self.name}, type={self.type}, iban={self.iban})>"


class JournalEntry(base, Archivable):
    __tablename__ = "journal_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    reference: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False, default="")
    # What the bank said about the other side of an imported movement. NULL for
    # hand-entered rows, which have no counterparty concept — a placeholder like
    # '' or 'unknown' would be a value a classification rule could match by
    # accident, and NULL cannot be.
    counterparty_name: Mapped[str | None] = mapped_column(String, nullable=True)
    counterparty_iban: Mapped[str | None] = mapped_column(String, nullable=True)
    # The entry this one exactly reverses. The lot replay treats an entry and
    # its reversal as if neither were recorded; everything else reads both.
    reverses_entry_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"), nullable=True)
    lines: Mapped[list["JournalLine"]] = relationship(
        "JournalLine", back_populates="entry", cascade="all, delete-orphan"
    )

    __table_args__ = (
        _live_unique("uq_journal_entry_reference", "reference"),
        _live_unique("uq_journal_entry_reverses", "reverses_entry_id"),
    )

    def __eq__(self, other) -> bool:
        return isinstance(other, JournalEntry) and self.id == other.id and self.reference == other.reference

    def __repr__(self) -> str:
        return f"<JournalEntry(id={self.id}, reference={self.reference}, date={self.entry_date})>"


class JournalLine(base, Archivable):
    __tablename__ = "journal_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id"), nullable=False)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    # What one unit cost in the base currency at the time of the transaction.
    # Cash in the base currency is 1, which is what lets cash and asset lines
    # share one shape.
    unit_price: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    # The line's whole value when it was stated rather than derived: a rate
    # like 1000/90000 does not terminate, so only the total is exact. Then
    # `unit_price` is `cost / quantity` rounded, for display only.
    cost: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    # The currency `unit_price` and `cost` are in. NULL is the base currency,
    # which every older row is. A non-base currency means the line has no euro
    # figure of its own: its euro value is derived from that currency's lots.
    price_unit_id: Mapped[int | None] = mapped_column(
        ForeignKey("units.id", name="fk_journal_lines_price_unit_id_units"), nullable=True
    )
    is_debit: Mapped[bool] = mapped_column(Boolean, nullable=False)

    entry: Mapped["JournalEntry"] = relationship("JournalEntry", back_populates="lines")
    account: Mapped["Account"] = relationship("Account")
    unit: Mapped["Unit"] = relationship("Unit", foreign_keys=[unit_id])
    price_unit: Mapped["Unit | None"] = relationship("Unit", foreign_keys=[price_unit_id])

    __table_args__ = (
        _live_unique("uq_journal_line_entry_account_unit_side", "entry_id", "account_id", "unit_id", "is_debit"),
    )

    @property
    def value(self) -> Decimal:
        return self.cost if self.cost is not None else self.quantity * self.unit_price

    def __eq__(self, other) -> bool:
        return (
            isinstance(other, JournalLine)
            and self.id == other.id
            and self.entry_id == other.entry_id
            and self.account_id == other.account_id
            and self.unit_id == other.unit_id
            and self.quantity == other.quantity
            and self.unit_price == other.unit_price
            and self.is_debit == other.is_debit
        )

    def __repr__(self) -> str:
        side = "dr" if self.is_debit else "cr"
        return f"<JournalLine(id={self.id}, entry_id={self.entry_id}, account_id={self.account_id}, {side} {self.quantity}@{self.unit_price})>"


class RuleKind(Enum):
    category = "category"  # the account is an expense, income or any other category
    transfer = "transfer"  # the account is an own account: the line is a move
    remittance = "remittance"  # the account is the counterpart abroad; the line waits in the pending bucket


class ClassificationKind(Enum):
    category = "category"  # every row of a ledger without transfer rules
    transfer = "transfer"  # the line is a move to final_account_id, an own account
    mirror = "mirror"  # the line is the other side of a transfer
    remittance = "remittance"  # the line sits in the pending bucket until completed


class Rule(base, Archivable):
    """Sends an imported line to an account when its conditions hold."""

    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The rule's `when` table as one canonical TOML inline table. Immutable,
    # like account_id: a classification's matched_rule_id must keep meaning
    # what matched.
    condition: Mapped[str] = mapped_column(String, nullable=False)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(String, nullable=True)
    # Immutable, like condition and account_id: a classification's rule must
    # keep meaning what matched. Never inferred from the account's type, so an
    # existing rule onto an asset clearing account stays a category rule. The
    # Python default is for rows inserted directly, as the server default is
    # for rows that predate the column.
    kind: Mapped[RuleKind] = mapped_column(
        SqlEnum(RuleKind), nullable=False, default=RuleKind.category, server_default="category"
    )
    # The non-base currency of a remittance rule, and only of one. Immutable
    # for the same reason as kind.
    unit_id: Mapped[int | None] = mapped_column(ForeignKey("units.id"), nullable=True)

    account: Mapped["Account"] = relationship("Account")
    unit: Mapped["Unit | None"] = relationship("Unit")

    __table_args__ = (
        CheckConstraint("(kind = 'remittance') = (unit_id IS NOT NULL)", name="ck_rule_remittance_unit"),
    )

    # Deliberately unconstrained: retired rules stay in the table, so a unique
    # condition would stop a retired rule from being recreated, and a duplicate
    # rule is dead weight rather than a conflict — first match wins.

    def __repr__(self) -> str:
        return f"<Rule(id={self.id}, condition={self.condition!r}, priority={self.priority}, account_id={self.account_id})>"


class Classification(base, Archivable):
    """What the classifier proposed for an imported line and where it ended up.

    The labelled record a later ML phase trains on, which is why it is written
    from the first line ever classified: it cannot be reconstructed from the
    ledger afterwards. At import both account columns hold the same value on
    both paths — they diverge only when a human corrects the line or `kohle-cli classification-rules run`
    moves it (rerun_rule_id records which), and that
    divergence is the entire record, so they must not be collapsed into one.
    """

    __tablename__ = "classifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    journal_entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id"), nullable=False)
    proposed_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    # NULL means no rule matched and the line fell through to a bucket — a
    # meaningful value rather than a tombstone, which is why a removed rule is
    # retired rather than deleted.
    matched_rule_id: Mapped[int | None] = mapped_column(ForeignKey("rules.id"), nullable=True)
    # The rule a `kohle-cli classification-rules run` moved this line with, set only on a line
    # that fell through at import. Not folded into matched_rule_id:
    # proposed_account_id must stay where the import entry put the line,
    # because `kohle-cli ledger-entries reclassify` and `kohle-cli ledger-entries split` find the original line through it.
    rerun_rule_id: Mapped[int | None] = mapped_column(ForeignKey("rules.id"), nullable=True)
    final_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    # Not derivable from proposed != final: correcting a line back onto the
    # account it started on leaves them equal on a row a human did touch.
    corrected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # What the line currently is, so a rule-made transfer is never mistaken for
    # a category classification or for a human correction (corrected).
    kind: Mapped[ClassificationKind] = mapped_column(
        SqlEnum(ClassificationKind),
        nullable=False,
        default=ClassificationKind.category,
        server_default="category",
    )
    # The transfer this row was absorbed into, by the entry id of the
    # transfer's statement line.
    mirror_of_entry_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"), nullable=True)
    # A remittance's counterpart and currency: the pending bucket is the final
    # account, so these cannot be read from it. The direction is not stored; it
    # is the sign of the line's statement amount.
    remittance_account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    remittance_unit_id: Mapped[int | None] = mapped_column(ForeignKey("units.id"), nullable=True)
    # The entry that completes the remittance; NULL while it is pending.
    completion_entry_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"), nullable=True)

    entry: Mapped["JournalEntry"] = relationship("JournalEntry", foreign_keys=[journal_entry_id])
    matched_rule: Mapped["Rule | None"] = relationship("Rule", foreign_keys=[matched_rule_id])
    # Only the final account gets a relationship; the proposed one is never
    # displayed, and an unused relationship is a lazy load waiting to fire
    # after the session has closed. Both sides need foreign_keys= because they
    # point at the same table.
    final_account: Mapped["Account"] = relationship("Account", foreign_keys=[final_account_id])
    remittance_account: Mapped["Account | None"] = relationship("Account", foreign_keys=[remittance_account_id])
    remittance_unit: Mapped["Unit | None"] = relationship("Unit", foreign_keys=[remittance_unit_id])

    # One classification per entry, so "the classification of this line" has a
    # single referent: correcting one is an update rather than an append, and a
    # read needs no max-per-entry subquery.
    __table_args__ = (
        _live_unique("uq_classification_journal_entry", "journal_entry_id"),
        # COALESCE(matched_rule_id, rerun_rule_id) is "the rule responsible",
        # which is only well defined if at most one is set.
        CheckConstraint("matched_rule_id IS NULL OR rerun_rule_id IS NULL", name="ck_classification_one_rule"),
        # A transfer has at most one mirror, and a mirror always names it.
        _live_unique("uq_classification_mirror_of", "mirror_of_entry_id"),
        CheckConstraint("(kind = 'mirror') = (mirror_of_entry_id IS NOT NULL)", name="ck_classification_mirror"),
        # A remittance always has its counterpart and unit, and nothing else carries them.
        CheckConstraint(
            "(kind = 'remittance') = (remittance_account_id IS NOT NULL) "
            "AND (remittance_account_id IS NULL) = (remittance_unit_id IS NULL)",
            name="ck_classification_remittance",
        ),
        _live_unique("uq_classification_completion", "completion_entry_id"),
        CheckConstraint("completion_entry_id IS NULL OR kind = 'remittance'", name="ck_classification_completion"),
    )

    def __repr__(self) -> str:
        return (
            f"<Classification(id={self.id}, entry_id={self.journal_entry_id}, "
            f"rule_id={self.matched_rule_id}, final_account_id={self.final_account_id})>"
        )


class SplitGroup(base, Archivable):
    """A trip/label a split can optionally be tagged under (design §2.2, §6).

    Deliberately thin: no date range, no member list, no owner — a trip's
    date range is derivable from its splits' entries and nothing in the
    spec asks for it. Created explicitly (`kohle-cli split-group add`) and looked up
    strictly, the same rule that stops a typo in `--from` from becoming a
    new account.
    """

    __tablename__ = "split_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        _live_unique("uq_split_group_name", "name"),
    )

    def __repr__(self) -> str:
        return f"<SplitGroup(id={self.id}, name={self.name!r})>"


class Split(base, Archivable):
    """The split of one imported line: where it links back to and what
    currently effects it.

    `adjusting_entry_id` is the *current* effecting entry, nullable because
    undo (issue 020) sets it to NULL — the split then has a history but no
    current allocation. UniqueConstraint(journal_entry_id) is what makes "the
    split of this line" a phrase with a single referent, so a second split of
    the same entry is an update, not a second row (design §4.4).

    `group_id` is nullable: a split created without `--group` behaves exactly
    as before (design §6). It names the trip the split belongs to, not the
    entry that currently effects it — it survives corrections to the split's
    allocation (design §2.2).
    """

    __tablename__ = "splits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    journal_entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id"), nullable=False)
    adjusting_entry_id: Mapped[int | None] = mapped_column(ForeignKey("journal_entries.id"), nullable=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("split_groups.id"), nullable=True)

    # Both relationships point at journal_entries, so SQLAlchemy needs the
    # join spelled out with foreign_keys= on each.
    entry: Mapped["JournalEntry"] = relationship("JournalEntry", foreign_keys=[journal_entry_id])
    adjusting_entry: Mapped["JournalEntry | None"] = relationship(
        "JournalEntry", foreign_keys=[adjusting_entry_id]
    )
    group: Mapped["SplitGroup | None"] = relationship("SplitGroup")

    __table_args__ = (
        _live_unique("uq_split_journal_entry", "journal_entry_id"),
    )

    def __repr__(self) -> str:
        return f"<Split(id={self.id}, entry_id={self.journal_entry_id}, adjusting_entry_id={self.adjusting_entry_id})>"


class Price(base, SoftDeletable):
    """Fetched valuation for a unit on a date. Written by `kohle-cli price fetch` from
    plugin results, read only by reporting — never by transaction recording.
    One row per unit per day, whatever the source."""

    __tablename__ = "prices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    price_date: Mapped[date] = mapped_column(Date, nullable=False)
    price: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False)
    # The currency this close is quoted in, written with the row so that rebinding
    # cannot reinterpret history. The Python default keeps the attribute loaded on
    # a detached row; the server default fills existing rows at migration.
    currency: Mapped[str] = mapped_column(
        String, nullable=False, default=BASE_CURRENCY, server_default=BASE_CURRENCY
    )

    unit: Mapped["Unit"] = relationship("Unit")

    __table_args__ = (
        _live_unique("uq_price_unit_date", "unit_id", "price_date"),
    )

    def __eq__(self, other) -> bool:
        return (
            isinstance(other, Price)
            and self.unit_id == other.unit_id
            and self.price_date == other.price_date
        )

    def __repr__(self) -> str:
        return f"<Price(unit_id={self.unit_id}, date={self.price_date}, price={self.price})>"


class PriceBinding(base, SoftDeletable):
    """Where a security's price comes from: a plugin and the symbol it knows
    the unit by, and the currency its closes are quoted in. At most one per unit."""

    __tablename__ = "price_bindings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    plugin_name: Mapped[str] = mapped_column(String, nullable=False)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    quote_currency: Mapped[str] = mapped_column(
        String, nullable=False, default=BASE_CURRENCY, server_default=BASE_CURRENCY
    )

    __table_args__ = (_live_unique("uq_price_binding_unit", "unit_id"),)


class Setting(base, SoftDeletable):
    __tablename__ = "settings"

    # An integer id, not the key, as primary key: the crud decorators record
    # entity.id into Operation.entity_id, an Integer.
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String, nullable=False)
    value: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (_live_unique("uq_setting_key", "key"),)


class SamplingRuleList(base, SoftDeletable):
    """The ledger's sampling rules, as the canonical text `kohle-cli net-worth-sampling set`
    takes. The live row with the highest id applies to the whole history. Earlier
    rows are kept so the audit trail's creates still point at what was set;
    nothing reads them for sampling."""

    __tablename__ = "sampling_rule_lists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rules: Mapped[str] = mapped_column(String, nullable=False)


# The effective_from of the entry that applies from the start of the ledger.
START = date.min


class CalendarEntry(base, SoftDeletable):
    """The workday (payroll) calendar from `effective_from` onward, until the
    next entry. `code` is an ISO 3166-2 code (`DE-BY`) or a country (`DE`)."""

    __tablename__ = "calendar_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    code: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (_live_unique("uq_calendar_entry_effective_from", "effective_from"),)


class PaydayEntry(base, SoftDeletable):
    """The rule payday follows from `effective_from` onward, until the next
    entry. `rule` is canonical recurrence text; `employer` is only a label."""

    __tablename__ = "payday_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    rule: Mapped[str] = mapped_column(String, nullable=False)
    employer: Mapped[str | None] = mapped_column(String, nullable=True)
    # The income account whose credits are this entry's observed paydays;
    # NULL: the rule alone.
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", name="fk_payday_entry_account"), nullable=True
    )
    account: Mapped["Account | None"] = relationship("Account")

    __table_args__ = (_live_unique("uq_payday_entry_effective_from", "effective_from"),)


class CapEntry(base, SoftDeletable):
    """A spending cap on an expense account from `effective_from` onward, until
    the account's next entry. `amount` and `rule` both NULL: no cap from that
    date (`kohle-cli spending-cap end`)."""

    __tablename__ = "cap_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    rule: Mapped[str | None] = mapped_column(String, nullable=True)

    account: Mapped["Account"] = relationship("Account")

    __table_args__ = (
        _live_unique("uq_cap_entry_account_effective_from", "account_id", "effective_from"),
        # Readers branch on `amount is None` and parse `rule` otherwise, so half
        # an end entry must not be storable.
        CheckConstraint("(amount IS NULL) = (rule IS NULL)", name="ck_cap_entry_end_is_both_null"),
    )
