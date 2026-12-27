from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from pathlib import Path

from kohle.domain.row_ref import RowRef


class AccountError(Exception):
    pass


class AccountNotFoundError(AccountError):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def __str__(self) -> str:
        return f"Account {self.name!r} not found"


class AccountIdNotFound(AccountError):
    def __init__(self, account_id: int) -> None:
        super().__init__()
        self.account_id = account_id

    def __str__(self) -> str:
        return f"No account with id {self.account_id}"


class ReservedAccountName(AccountError):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def __str__(self) -> str:
        return f"{self.name!r} is reserved: kohle finds its own account by that name"


class KohleAccountFixed(AccountError):
    """`change` is the past participle of what was refused, such as "renamed"."""

    def __init__(self, name: str, change: str) -> None:
        super().__init__()
        self.name = name
        self.change = change

    def __str__(self) -> str:
        return f"{self.name!r} is kohle's own account and cannot be {self.change}"


class EmptyAccountName(AccountError):
    def __str__(self) -> str:
        return "Account name cannot be empty"


class DuplicateAccountName(AccountError):
    def __init__(self, account_name: str) -> None:
        super().__init__()
        self.account_name = account_name

    def __str__(self) -> str:
        return f"Account {self.account_name} already exists"


class EmptyIBAN(AccountError):
    def __str__(self) -> str:
        return "IBAN cannot be empty"


class DuplicateIBAN(AccountError):
    """`held_as` and `holder` name the clash where the other account spells the
    IBAN differently."""

    def __init__(self, iban: str, held_as: str | None = None, holder: str | None = None) -> None:
        super().__init__()
        self.iban = iban
        self.held_as = held_as
        self.holder = holder

    def __str__(self) -> str:
        if self.holder is None or self.held_as == self.iban:
            return f"IBAN {self.iban} already exists"
        return f"IBAN {self.iban} already exists as {self.held_as} on {self.holder}"


class ParentAccountNotFound(AccountError):
    def __init__(self, parent_name: str) -> None:
        super().__init__()
        self.parent_name = parent_name

    def __str__(self) -> str:
        return f"Parent account {self.parent_name} not found"


class ParentHasPostings(AccountError):
    """Adding a child makes the parent a non-leaf, and its postings would stay
    on it: it can no longer be posted to, and nothing can move them."""

    def __init__(self, parent_name: str) -> None:
        super().__init__()
        self.parent_name = parent_name

    def __str__(self) -> str:
        return (
            f"Account {self.parent_name!r} already has postings and cannot become a parent; "
            "its postings would be stranded on it"
        )


class ParentIsRuleTarget(AccountError):
    def __init__(self, parent_name: str) -> None:
        super().__init__()
        self.parent_name = parent_name

    def __str__(self) -> str:
        return (
            f"Account {self.parent_name!r} is where a rule sends lines and cannot become a parent; "
            "a rule must send lines to a leaf account"
        )


class ParentIsBucket(AccountError):
    def __init__(self, parent_name: str) -> None:
        super().__init__()
        self.parent_name = parent_name

    def __str__(self) -> str:
        return f"Account {self.parent_name!r} is one of kohle's buckets and cannot have sub-accounts"


class ParentInsideAccount(AccountError):
    def __init__(self, account_name: str, parent_name: str) -> None:
        super().__init__()
        self.account_name = account_name
        self.parent_name = parent_name

    def __str__(self) -> str:
        return f"Account {self.account_name!r} cannot go under {self.parent_name!r}, which is inside it"


class MoveAcrossPeople(AccountError):
    """`into` says which way the refused move crossed the People subtree."""

    def __init__(self, account_name: str, into: bool) -> None:
        super().__init__()
        self.account_name = account_name
        self.into = into

    def __str__(self) -> str:
        direction = "into" if self.into else "out of"
        return (
            f"Account {self.account_name!r} cannot move {direction} People: "
            "People decides net worth for every past date"
        )


class PostingOnParent(AccountError):
    def __init__(self, account_name: str) -> None:
        super().__init__()
        self.account_name = account_name

    def __str__(self) -> str:
        return f"Account {self.account_name!r} has sub-accounts and cannot hold postings"


class RuleOnParent(AccountError):
    def __init__(self, account_name: str) -> None:
        super().__init__()
        self.account_name = account_name

    def __str__(self) -> str:
        return f"Account {self.account_name!r} has sub-accounts, so no rule can send lines to it"


class UnitError(Exception):
    pass


class NotACurrencyUnit(UnitError):
    """A price currency is a currency unit other than the base."""

    def __init__(self, identifier: str, kind: str) -> None:
        super().__init__()
        self.identifier = identifier
        self.kind = kind

    def __str__(self) -> str:
        return f"{self.identifier} ({self.kind}) cannot be a price currency: it must be a currency unit other than the base currency"


class UnitNotFoundError(UnitError):
    def __init__(self, identifier: str) -> None:
        super().__init__()
        self.identifier = identifier

    def __str__(self) -> str:
        return f"Unit {self.identifier} not found"


class UnknownInstruments(UnitError):
    def __init__(self, identifiers: list[str]) -> None:
        super().__init__()
        self.identifiers = identifiers

    def __str__(self) -> str:
        names = ", ".join(repr(i) for i in self.identifiers)
        hints = "; ".join(f"kohle-cli unit add {i} <name>" for i in self.identifiers)
        return f"Unknown instruments: {names}. Add them first, e.g. {hints}"


class NotASecurityUnit(UnitError):
    def __init__(self, identifier: str, kind: str) -> None:
        super().__init__()
        self.identifier = identifier
        self.kind = kind

    def __str__(self) -> str:
        return f"Unit {self.identifier!r} is a {self.kind}, not a security"


class UnitIdNotFound(UnitError):
    def __init__(self, unit_id: int) -> None:
        super().__init__()
        self.unit_id = unit_id

    def __str__(self) -> str:
        return f"No unit with id {self.unit_id}"


class DuplicateUnit(UnitError):
    def __init__(self, identifier: str) -> None:
        super().__init__()
        self.identifier = identifier

    def __str__(self) -> str:
        return f"Unit {self.identifier} already exists"


class EmptyUnitIdentifier(UnitError):
    def __str__(self) -> str:
        return "Unit identifier cannot be empty"


class JournalError(Exception):
    pass


class ImportedEntryDescription(JournalError):
    def __init__(self, entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id

    def __str__(self) -> str:
        return f"Entry {self.entry_id} was imported: its description is the bank's and cannot be changed"


class DuplicateJournalEntry(JournalError):
    def __init__(self, reference: str) -> None:
        super().__init__()
        self.reference = reference

    def __str__(self) -> str:
        return f"Journal entry {self.reference} already exists"


class UnbalancedEntry(JournalError):
    """`currency` names the price currency the entry fails to balance in; `None`
    is the base currency, whose message is the one every entry has always had."""

    def __init__(self, debit_total, credit_total, currency: str | None = None) -> None:
        super().__init__()
        self.debit_total = debit_total
        self.credit_total = credit_total
        self.currency = currency

    def __str__(self) -> str:
        where = "" if self.currency is None else f" in {self.currency}"
        return f"Entry does not balance{where}: debits {self.debit_total} against credits {self.credit_total}"


class NonPositiveQuantity(JournalError):
    """A stated total or a price currency makes the quantity a divisor or a
    weight, so it has to be above 0."""

    def __init__(self, quantity: Decimal) -> None:
        super().__init__()
        self.quantity = quantity

    def __str__(self) -> str:
        return f"Quantity must be above 0 when a total or a price currency is given, got {self.quantity}"


class CurrencyLineNotAtPar(JournalError):
    """A line of the price currency itself carries rupees and no euro figure,
    so it is priced at 1 with no stated total."""

    def __init__(self, identifier: str) -> None:
        super().__init__()
        self.identifier = identifier

    def __str__(self) -> str:
        return f"A line of {self.identifier} priced in {self.identifier} must be at price 1 with no total"


class ConversionBetweenCurrencies(JournalError):
    def __init__(self, unit: str, currency: str) -> None:
        super().__init__()
        self.unit = unit
        self.currency = currency

    def __str__(self) -> str:
        return (
            f"{self.unit} cannot be priced in {self.currency}: "
            "converting between two currencies other than the base is not supported"
        )


class CurrencyInflowWithoutRate(JournalError):
    """A credit priced in a currency that is not a currency line on an own
    account is currency arriving from outside, which has no euro value
    without a rate."""

    def __init__(self, account: str, currency: str) -> None:
        super().__init__()
        self.account = account
        self.currency = currency

    def __str__(self) -> str:
        return (
            f"'{self.account}' is credited in {self.currency} with no euro value; "
            "currency arriving needs a rate (record --rate)"
        )


class PostingToNonLeafAccount(JournalError):
    """Parent balances are the sum of their children, so a posting that lands on
    a parent silently breaks every rollup."""

    def __init__(self, account_id: int) -> None:
        super().__init__()
        self.account_id = account_id

    def __str__(self) -> str:
        return f"Account id {self.account_id} has children and cannot be posted to directly"


class EmptyEntry(JournalError):
    def __str__(self) -> str:
        return "Journal entry must have at least two lines"


class BaseCurrencyAsCrossUnit(JournalError):
    """--from-unit/--to-unit name a non-base unit only; the base currency is
    the default and needs no unit flag at all."""

    def __str__(self) -> str:
        return "The base currency is the default; omit the unit flags"


class DuplicateLineInEntry(JournalError):
    """Maps `uq_journal_line_entry_account_unit_side`: two --line values on
    the same account, unit and side should be combined into one line rather
    than posted separately (design §5.3)."""

    def __str__(self) -> str:
        return "Two lines on the same account, unit and side; combine them"


class RuleError(Exception):
    pass


class RuleNotFoundError(RuleError):
    def __init__(self, rule_id: int) -> None:
        super().__init__()
        self.rule_id = rule_id

    def __str__(self) -> str:
        return f"Rule id {self.rule_id} not found"


class MalformedRuleFile(RuleError):
    """One problem in a rule's conditions, named by rule position and key, as
    MalformedStatementRow names a row and a field."""

    def __init__(self, position: int | None, key: str | None, problem: str) -> None:
        super().__init__()
        self.position = position
        self.key = key
        self.problem = problem

    def at(self, position: int) -> "MalformedRuleFile":
        return MalformedRuleFile(position, self.key, self.problem)

    def __str__(self) -> str:
        where = ", ".join(
            part for part in (f"rule {self.position}" if self.position is not None else None, self.key) if part
        )
        return f"{where}: {self.problem}" if where else self.problem


class RulesChanged(RuleError):
    def __init__(self, base: str, current: str) -> None:
        super().__init__()
        self.base = base
        self.current = current

    def __str__(self) -> str:
        return (
            "the rules changed after this file was rendered; run `kohle-cli classification-rules show` or `kohle-cli classification-rules edit` again, "
            "or delete the base line to apply it over the current rules"
        )


class ClassificationError(Exception):
    pass


class ClassifyPlanChanged(ClassificationError):
    def __str__(self) -> str:
        return "the ledger changed since the preview; run `kohle-cli classification-rules run` again"


class NoClassificationForEntry(ClassificationError):
    """Raised by `kohle-cli ledger-entries reclassify` and `kohle-cli ledger-entries split` for an unknown entry id or one
    that was never classified — hand-entered `record`/`record-split` entries
    have no classification row to correct or split."""

    def __init__(self, entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id

    def __str__(self) -> str:
        return (
            f"Journal entry id {self.entry_id} has no classification record; "
            "only imported cash lines can be reclassified or split"
        )


class NotAFallThrough(ClassificationError):
    def __init__(self, entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id

    def __str__(self) -> str:
        return f"Entry {self.entry_id} is not in an unclassified bucket; only a fall-through line can be joined"


class NotATransfer(ClassificationError):
    def __init__(self, entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id

    def __str__(self) -> str:
        return f"Entry {self.entry_id} is not a transfer"


class TransferHasMirror(ClassificationError):
    def __init__(self, entry_id: int, mirror_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id
        self.mirror_id = mirror_id

    def __str__(self) -> str:
        return f"Transfer {self.entry_id} already has a mirror, entry {self.mirror_id}; `kohle-cli transfer unjoin {self.mirror_id}` first"


class NotTheMirror(ClassificationError):
    def __init__(self, line_id: int, transfer_id: int, reason: str) -> None:
        super().__init__()
        self.line_id = line_id
        self.transfer_id = transfer_id
        self.reason = reason

    def __str__(self) -> str:
        return f"Entry {self.line_id} cannot be the mirror of transfer {self.transfer_id}: {self.reason}"


class NotAMirror(ClassificationError):
    def __init__(self, entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id

    def __str__(self) -> str:
        return f"Entry {self.entry_id} is not the mirror of a transfer"


class IsAMirror(ClassificationError):
    def __init__(self, entry_id: int, transfer_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id
        self.transfer_id = transfer_id

    def __str__(self) -> str:
        return (
            f"Entry {self.entry_id} is the mirror of transfer {self.transfer_id}; "
            f"`kohle-cli transfer unjoin {self.entry_id}` first"
        )


class InvalidTransferTarget(ClassificationError):
    def __init__(self, account_name: str, reason: str) -> None:
        super().__init__()
        self.account_name = account_name
        self.reason = reason

    def __str__(self) -> str:
        return f"Account {self.account_name!r} cannot be a transfer's counterpart: {self.reason}"


class NotARemittance(ClassificationError):
    def __init__(self, entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id

    def __str__(self) -> str:
        return f"Entry {self.entry_id} is not a remittance"


class RemittanceCompleted(ClassificationError):
    def __init__(self, entry_id: int, completion_entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id
        self.completion_entry_id = completion_entry_id

    def __str__(self) -> str:
        return (
            f"Remittance {self.entry_id} is completed by entry {self.completion_entry_id}; "
            f"`kohle-cli remittance uncomplete {self.entry_id}` first"
        )


class RemittanceNotCompleted(ClassificationError):
    def __init__(self, entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id

    def __str__(self) -> str:
        return f"Remittance {self.entry_id} is not completed"


class SplitError(Exception):
    pass


class NotSplittable(SplitError):
    """A transfer, or the absorbed mirror of one, is a move between own accounts:
    splitting it would take shares out of a balance the move already settled."""

    def __init__(self, entry_id: int, reason: str) -> None:
        super().__init__()
        self.entry_id = entry_id
        self.reason = reason

    def __str__(self) -> str:
        return f"Entry {self.entry_id} cannot be split: {self.reason}"


class NotAPersonAccount(SplitError):
    """`kohle-cli ledger-entries split`'s target must be a leaf under the People branch, not any
    account that happens to resolve by name."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def __str__(self) -> str:
        return f"Account {self.name!r} is not under the People branch"


class SplitDoesNotSumToLine(SplitError):
    """--mine plus every --share must equal the original line's quantity
    exactly — the arithmetic check `--mine` exists to make falsifiable
    (design §4.1)."""

    def __init__(self, line_quantity: Decimal, given: Decimal) -> None:
        super().__init__()
        self.line_quantity = line_quantity
        self.given = given

    def __str__(self) -> str:
        # normalize() drops the zeros the stored scale pads onto a quantity
        # (64.00000000), which are noise in a message a person reads.
        return f"Split shares sum to {self.given.normalize():f}, not the line's {self.line_quantity.normalize():f}"


class EmptySplitGroupName(SplitError):
    def __str__(self) -> str:
        return "Split group name cannot be empty"


class DuplicateSplitGroup(SplitError):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def __str__(self) -> str:
        return f"Split group {self.name} already exists"


class SplitGroupNotFound(SplitError):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def __str__(self) -> str:
        return f"Split group {self.name!r} not found"


class SplitGroupIdNotFound(SplitError):
    def __init__(self, group_id: int) -> None:
        super().__init__()
        self.group_id = group_id

    def __str__(self) -> str:
        return f"No split group with id {self.group_id}"


class NoSplitForEntry(SplitError):
    def __init__(self, entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id

    def __str__(self) -> str:
        return f"Journal entry id {self.entry_id} has no current split"


class EntryAlreadySplit(SplitError):
    """`kohle-cli ledger-entries reclassify` reverses the original line's full quantity out of
    final_account_id; on a split line that account only holds the own
    share, so reclassifying would silently corrupt the balance (design
    §5.4). Refused rather than made split-aware."""

    def __init__(self, entry_id: int) -> None:
        super().__init__()
        self.entry_id = entry_id

    def __str__(self) -> str:
        return (
            f"Journal entry id {self.entry_id} is split; undo the split with "
            f"`kohle-cli ledger-entries unsplit {self.entry_id}`, reclassify, then split again"
        )


class EndDatePrecedesStartDateError(Exception):
    def __init__(self, start_date: str, end_date: str) -> None:
        super().__init__()
        self.start_date = start_date
        self.end_date = end_date

    def __str__(self) -> str:
        return f"End date {self.end_date} precedes start_date {self.start_date}"


QueryJournalByPeriodError = \
        JournalError | \
        EndDatePrecedesStartDateError | \
        AccountNotFoundError

class MalformedStatementRow(Exception):
    def __init__(self, row_number: int, field: str, problem: str) -> None:
        super().__init__()
        self.row_number = row_number
        self.field = field
        self.problem = problem

    def __str__(self) -> str:
        return f"Statement row {self.row_number}: {self.field} {self.problem}"


class DuplicateReferenceInStatement(Exception):
    def __init__(self, reference: str, first_row_number: int, row_number: int) -> None:
        super().__init__()
        self.reference = reference
        self.first_row_number = first_row_number
        self.row_number = row_number

    def __str__(self) -> str:
        return (
            f"Statement rows {self.first_row_number} and {self.row_number} "
            f"share the reference {self.reference!r}"
        )


class MissingInstrumentAccount(Exception):
    def __str__(self) -> str:
        return "The statement contains trades; name the instrument account they post to"


StatementError = MalformedStatementRow | DuplicateReferenceInStatement | MissingInstrumentAccount

ImportStatementError = \
        StatementError | \
        AccountError | \
        JournalError | \
        UnitError | \
        RuleError | \
        ClassificationError

RecordEntryError = AccountError | UnitError | JournalError | BaseCurrencyAsCrossUnit

ApplyRulesError = RuleError | AccountError | UnitError

ClassifyRulesError = AccountError | JournalError | ClassificationError | RuleError

class LotShortfall(Exception):
    def __init__(
        self, entry_id: int, unit_identifier: str, account_name: str, entry_date: date, shortfall: Decimal
    ) -> None:
        super().__init__()
        self.entry_id = entry_id
        self.unit_identifier = unit_identifier
        self.account_name = account_name
        self.entry_date = entry_date
        self.shortfall = shortfall

    def __str__(self) -> str:
        return (
            f"{self.unit_identifier} in {self.account_name!r} on {self.entry_date}: "
            f"disposes of {self.shortfall.normalize():f} more than the account holds; "
            "is an earlier purchase missing?"
        )


class UnbalancedOwnMove(Exception):
    def __init__(
        self, entry_id: int, entry_date: date, unit_identifier: str, moved_out: Decimal, moved_in: Decimal
    ) -> None:
        super().__init__()
        self.entry_id = entry_id
        self.entry_date = entry_date
        self.unit_identifier = unit_identifier
        self.moved_out = moved_out
        self.moved_in = moved_in

    def __str__(self) -> str:
        return (
            f"Entry {self.entry_id} on {self.entry_date} moves {self.moved_out.normalize():f} "
            f"{self.unit_identifier} out of own accounts but {self.moved_in.normalize():f} in; "
            "record the move and any sale or purchase as separate entries"
        )


class SecurityMoveWithPeople(Exception):
    def __init__(
        self, entry_id: int, entry_date: date, unit_identifier: str, own_account: str, people_account: str
    ) -> None:
        super().__init__()
        self.entry_id = entry_id
        self.entry_date = entry_date
        self.unit_identifier = unit_identifier
        self.own_account = own_account
        self.people_account = people_account

    def __str__(self) -> str:
        return (
            f"Entry {self.entry_id} on {self.entry_date} moves {self.unit_identifier} between own account "
            f"{self.own_account!r} and People account {self.people_account!r}; "
            "moving securities to or from people is not supported yet"
        )


class CurrencyWithPeople(Exception):
    def __init__(self, entry_id: int, entry_date: date, unit_identifier: str, people_account: str) -> None:
        super().__init__()
        self.entry_id = entry_id
        self.entry_date = entry_date
        self.unit_identifier = unit_identifier
        self.people_account = people_account

    def __str__(self) -> str:
        return (
            f"Entry {self.entry_id} on {self.entry_date} puts {self.unit_identifier} on People account "
            f"{self.people_account!r}; currencies other than EUR cannot be owed by people"
        )


LotError = LotShortfall | UnbalancedOwnMove | SecurityMoveWithPeople | CurrencyWithPeople


BalanceError = AccountError | JournalError | LotError

# AccountError survives an infrastructure failure resolving a bucket; the one
# AccountError case the use case actually handles — AccountNotFoundError,
# meaning nothing has ever been imported — is swallowed into an empty list
# rather than reaching here (design §6.2).
ListUnclassifiedError = AccountError | ClassificationError

ListUnmirroredError = AccountError | ClassificationError

ListPendingRemittancesError = ClassificationError

# BalanceError carries the LotShortfall an incoming completion would cause
# (design §9.4) and the JournalError from posting.
RemittanceError = ClassificationError | BalanceError

# JournalError surfaces PostingToNonLeafAccount from validate_lines inside
# post_entry, unchanged and not re-implemented for the adjusting entry
# (design §7.4). SplitError surfaces EntryAlreadySplit, the guard added so
# ledger-entries reclassify refuses a split line rather than silently corrupting it
# (design §5.4).
ReclassifyError = AccountError | JournalError | ClassificationError | SplitError

# JournalError surfaces PostingToNonLeafAccount from validate_lines inside
# post_entry for the adjusting entry, and DuplicateLineInEntry for two
# persons named twice in one invocation (design §4.3).
SplitImportedEntryError = AccountError | JournalError | ClassificationError | SplitError

JoinTransferError = AccountError | JournalError | ClassificationError | SplitError


class PriceError(Exception):
    pass


class NotAQuoteCurrency(PriceError):
    def __init__(self, code: str) -> None:
        super().__init__()
        self.code = code

    def __str__(self) -> str:
        return f"{self.code!r} is not EUR or a currency unit, so it cannot be a quote currency"


class RateNotQuotedInEur(PriceError):
    def __init__(self, identifier: str, code: str) -> None:
        super().__init__()
        self.identifier = identifier
        self.code = code

    def __str__(self) -> str:
        return f"The rate of {self.identifier!r} is a price in EUR, so it cannot be quoted in {self.code!r}"


class UnknownImporterPlugin(Exception):
    def __str__(self) -> str:
        return "Plugin not found"


class UnknownPricePlugin(PriceError):
    def __init__(self, name: str, available: list[str]) -> None:
        super().__init__()
        self.name = name
        self.available = available

    def __str__(self) -> str:
        installed = ", ".join(self.available) if self.available else "none installed"
        return f"Unknown price plugin {self.name!r}. Available: {installed}"


class EmptyPriceSymbol(PriceError):
    def __str__(self) -> str:
        return "Price symbol cannot be empty"


SetPriceSourceError = UnitError | PriceError


class MissingCloseResult(Exception):
    def __init__(self, symbol: str) -> None:
        super().__init__()
        self.symbol = symbol

    def __str__(self) -> str:
        return f"Plugin returned no result for symbol {self.symbol!r}"


class NonPositivePrice(Exception):
    def __init__(self, price: Decimal) -> None:
        super().__init__()
        self.price = price

    def __str__(self) -> str:
        return f"Close price {self.price} must be a positive finite number"


class FutureCloseDate(Exception):
    def __init__(self, price_date: date, today: date) -> None:
        super().__init__()
        self.price_date = price_date
        self.today = today

    def __str__(self) -> str:
        return f"Close dated {self.price_date} is after today ({self.today})"


class NonBaseCurrency(Exception):
    """A close in `currency` for a binding that quotes in `base`."""

    def __init__(self, currency: str, base: str) -> None:
        super().__init__()
        self.currency = currency
        self.base = base

    def __str__(self) -> str:
        return f"Close is in {self.currency!r}, but its binding quotes in {self.base}"


class UnrequestedSymbol(Exception):
    def __init__(self, plugin_name: str, symbol: str) -> None:
        super().__init__()
        self.plugin_name = plugin_name
        self.symbol = symbol

    def __str__(self) -> str:
        return f"Plugin {self.plugin_name!r} returned a result for unrequested symbol {self.symbol!r}; ignored"


PriceRejection = MissingCloseResult | NonPositivePrice | FutureCloseDate | NonBaseCurrency

ListPriceTargetsError = BalanceError | PriceError

ValuationError = BalanceError | PriceError




RealisedError = BalanceError | LotError

PositionsError = BalanceError | LotError | PriceError


class SettingError(Exception):
    pass


class UnknownSetting(SettingError):
    def __init__(self, key: str, known: list[str]) -> None:
        super().__init__()
        self.key = key
        self.known = known

    def __str__(self) -> str:
        if not self.known:
            return f"unknown setting {self.key!r}; there are no ledger settings"
        return f"unknown setting {self.key!r}; known settings: {', '.join(self.known)}"


class InvalidSettingValue(SettingError):
    def __init__(self, key: str, value: object, expected: str) -> None:
        super().__init__()
        self.key = key
        self.value = value
        self.expected = expected

    def __str__(self) -> str:
        return f"invalid {self.key} {self.value!r}; expected {self.expected}"


class SettingDiffers(SettingError):
    def __init__(self, path: Path, key: str, stored: str | None, wanted: str) -> None:
        super().__init__()
        self.path = path
        self.key = key
        self.stored = stored
        self.wanted = wanted

    def __str__(self) -> str:
        setter = f"`kohle-cli setting set {self.key} {self.wanted}`"
        if self.stored is None:
            return f"ledger at {self.path} has no {self.key}; set it with {setter}"
        return (
            f"ledger at {self.path} has {self.key} = {self.stored} but init.toml says {self.wanted}; "
            f"init never changes an existing ledger, {setter} does"
        )


class StateNotASetting(SettingError):
    def __str__(self) -> str:
        return (
            "state is not a setting; record a move with "
            "`kohle-cli workday-calendar set --from <start|YYYY-MM-DD> <code>`"
        )


class DeviceKeyNotASetting(SettingError):
    def __init__(self, key: str, config_path: Path) -> None:
        super().__init__()
        self.key = key
        self.config_path = config_path

    def __str__(self) -> str:
        return f"`{self.key}` is a device key; edit {self.config_path}"


class DeviceConfigError(Exception):
    pass


class InvalidDeviceValue(DeviceConfigError):
    def __init__(self, key: str, value: object, expected: str) -> None:
        super().__init__()
        self.key = key
        self.value = value
        self.expected = expected

    def __str__(self) -> str:
        return f"invalid {self.key} {self.value!r}; expected {self.expected}"


class UnknownDeviceKey(DeviceConfigError):
    def __init__(self, key: str, known: list[str]) -> None:
        super().__init__()
        self.key = key
        self.known = known

    def __str__(self) -> str:
        return f"unknown device key {self.key!r}; known device keys: {', '.join(self.known)}"


class BadConfigFile(DeviceConfigError):
    def __init__(self, path: Path, reason: str | UnknownDeviceKey | InvalidDeviceValue) -> None:
        super().__init__()
        self.path = path
        self.reason = reason

    def __str__(self) -> str:
        return f"{self.path}: {self.reason}"


class DeviceIsReader(DeviceConfigError):
    def __init__(self, config_path: Path) -> None:
        super().__init__()
        self.config_path = config_path

    def __str__(self) -> str:
        return f"this device is configured as a reader; `ledger.mode` is set in {self.config_path}"


class RecurrenceError(Exception):
    pass


class InvalidRecurrence(RecurrenceError):
    def __init__(self, text: str, expected: str) -> None:
        super().__init__()
        self.text = text
        self.expected = expected

    def __str__(self) -> str:
        return f"invalid rule {self.text!r}; expected {self.expected}"


class SamplingError(Exception):
    pass


class EmptySamplingRules(SamplingError):
    def __str__(self) -> str:
        return 'no sampling rules given; write "<role>: <rule>; …" with role mid-month'


class InvalidRole(SamplingError):
    def __init__(self, item: str, role: str | None) -> None:
        super().__init__()
        self.item = item
        self.role = role

    def __str__(self) -> str:
        if self.role is None:
            return f'{self.item!r} has no role; write "<role>: <rule>" with role mid-month'
        return f"unknown role {self.role!r} in {self.item!r}; roles: mid-month"


class SalaryIsPayday(SamplingError):
    def __init__(self, item: str) -> None:
        super().__init__()
        self.item = item

    def __str__(self) -> str:
        return (
            "the salary rows are taken on each payday, not from the sampling list; "
            'set payday with `kohle-cli payday set --from <start|YYYY-MM-DD> "<rule>"`'
        )


SamplingRulesError = SamplingError | InvalidRecurrence


class CalendarError(Exception):
    pass


class NoStartCalendar(CalendarError):
    def __str__(self) -> str:
        return (
            "no workday calendar from the start of the ledger; "
            "record it with `kohle-cli workday-calendar set --from start <code>`"
        )


class UnknownCalendarCode(CalendarError):
    def __init__(self, value: object, accepted: Sequence[str]) -> None:
        super().__init__()
        self.value = value
        self.accepted = accepted

    def __str__(self) -> str:
        accepted = ", ".join(self.accepted) if self.accepted else "no calendar plugin is installed"
        return f"unknown workday calendar {self.value!r}; accepted: {accepted}"


class UnqualifiedCalendarCode(CalendarError):
    def __init__(self, value: str, qualified: Sequence[str]) -> None:
        super().__init__()
        self.value = value
        self.qualified = qualified

    def __str__(self) -> str:
        return f"workday calendar {self.value!r} has no country; write {' or '.join(self.qualified)}"


class StartCalendarDiffers(CalendarError):
    def __init__(self, path: Path, stored: str | None, wanted: str) -> None:
        super().__init__()
        self.path = path
        self.stored = stored
        self.wanted = wanted

    def __str__(self) -> str:
        mover = f"`kohle-cli workday-calendar set --from start {self.wanted}`"
        if self.stored is None:
            return f"ledger at {self.path} has no workday calendar from the start; record it with {mover}"
        return (
            f"ledger at {self.path} has workday calendar {self.stored} from the start but init.toml says "
            f"{self.wanted}; init never changes an existing ledger, {mover} does"
        )


class PaydayError(Exception):
    pass


class NoStartPayday(PaydayError):
    def __str__(self) -> str:
        return (
            "no payday from the start of the ledger; "
            'record it with `kohle-cli payday set --from start "<rule>"`'
        )


class NotASalaryAccount(PaydayError):
    def __init__(self, name: str, problem: str, accepted: Sequence[str]) -> None:
        super().__init__()
        self.name = name
        self.problem = problem
        self.accepted = accepted

    def __str__(self) -> str:
        head = f"{self.name!r} cannot be the salary account: {self.problem}"
        if not self.accepted:
            return (
                f"{head}; no income account can be yet, "
                "add one with `kohle-cli account add <name> --type income`"
            )
        return f"{head}; income accounts that can: {', '.join(self.accepted)}"


PaydayWriteError = PaydayError | InvalidRecurrence | AccountError
PaydayReadError = PaydayError | InvalidRecurrence | AccountError | JournalError
PaydayDatesError = PaydayReadError | CalendarError


class InitFileError(Exception):
    pass


class UnknownInitKey(InitFileError):
    def __init__(self, key: str, known: list[str]) -> None:
        super().__init__()
        self.key = key
        self.known = known

    def __str__(self) -> str:
        return f"unknown key {self.key!r}; known keys: {', '.join(self.known)}"


class MissingInitKeys(InitFileError):
    def __init__(self, keys: list[str]) -> None:
        super().__init__()
        self.keys = keys

    def __str__(self) -> str:
        return f"missing {', '.join(self.keys)}"


HistoryError = ValuationError | SamplingRulesError | CalendarError | PaydayReadError


class CapError(Exception):
    pass


class UncappableAccount(CapError):
    def __init__(self, name: str, problem: str, cappable: Sequence[str]) -> None:
        super().__init__()
        self.name = name
        self.problem = problem
        self.cappable = cappable

    def __str__(self) -> str:
        head = f"cannot cap {self.name!r}: {self.problem}"
        if not self.cappable:
            return (
                f"{head}; no account can be capped yet, "
                "add an expense account with `kohle-cli account add <name>`"
            )
        return f"{head}; accounts that can be capped: {', '.join(self.cappable)}"


class InvalidCapAmount(CapError):
    def __init__(self, amount: object) -> None:
        super().__init__()
        self.amount = amount

    def __str__(self) -> str:
        return f"invalid cap amount {self.amount}; expected a number of 0 or more"


class NoCapInForce(CapError):
    def __init__(self, name: str, on: date) -> None:
        super().__init__()
        self.name = name
        self.on = on

    def __str__(self) -> str:
        return f"{self.name} has no cap in force on {self.on}; `kohle-cli spending-cap list` shows its history"


CapWriteError = CapError | AccountError | InvalidRecurrence
BudgetError = CapError | AccountError | JournalError | InvalidRecurrence | CalendarError | PaydayError | LotError
SpendingError = AccountError | JournalError | LotError


class OperationError(Exception):
    """A failure while reading or reverting the audit trail."""


class GroupNotFound(OperationError):
    def __init__(self, group_id: int) -> None:
        super().__init__()
        self.group_id = group_id

    def __str__(self) -> str:
        return f"No group {self.group_id}"


class NothingToUndo(OperationError):
    def __str__(self) -> str:
        return "Nothing to undo"


class NothingToRedo(OperationError):
    def __str__(self) -> str:
        return "Nothing to redo"


class GroupNotUndoable(OperationError):
    def __init__(self, group_id: int, label: str | None) -> None:
        super().__init__()
        self.group_id = group_id
        self.label = label

    def __str__(self) -> str:
        # Only a group recorded before undo existed has no label.
        if self.label is None:
            return f"Group {self.group_id} was recorded before undo existed and cannot be undone"
        return f"Group {self.group_id} ({self.label}) cannot be undone"


class GroupAlreadyUndone(OperationError):
    def __init__(self, group_id: int, undone_by: int) -> None:
        super().__init__()
        self.group_id = group_id
        self.undone_by = undone_by

    def __str__(self) -> str:
        return f"Group {self.group_id} is already undone by group {self.undone_by}; redo, or undo {self.undone_by}"


class BlockReason(Enum):
    later_change = "later_change"
    referenced = "referenced"
    uses_undone = "uses_undone"
    same_key = "same_key"
    lots = "lots"
    tree = "tree"


@dataclass(frozen=True, slots=True)
class Blocker:
    group_id: int | None
    label: str | None
    row: RowRef | None = None  # set only when no group recorded the row


class UndoBlocked(OperationError):
    """An undo or redo refused because of other groups, newest first.
    `group_id` and `label` name the write whose effect was to go or come back."""

    def __init__(
        self,
        group_id: int,
        label: str,
        redo: bool,
        reason: BlockReason,
        blockers: tuple[Blocker, ...],
        detail: str | None = None,
    ) -> None:
        super().__init__()
        self.detail = detail
        self.group_id = group_id
        self.label = label
        self.redo = redo
        self.reason = reason
        self.blockers = blockers

    def __str__(self) -> str:
        verb = "redo" if self.redo else "undo"
        groups = [b for b in self.blockers if b.group_id is not None]
        noun = "group" if len(groups) == 1 else "groups"
        named = f"{noun} {', '.join(f'{b.group_id} ({b.label})' for b in groups)}"
        advice = f" Undo {', then '.join(str(b.group_id) for b in groups)} first." if groups else ""
        rows = [f"{b.row.table} {b.row.row_id}" for b in self.blockers if b.row is not None]
        if self.reason is BlockReason.later_change:
            problem = f"{named} changed the same rows later"
        elif self.reason is BlockReason.referenced:
            users = " and ".join(([named] if groups else []) + rows)
            problem = f"what it created is still used by {users}"
        elif self.reason is BlockReason.uses_undone:
            problem = f"it would use what {named} undid"
        elif self.reason is BlockReason.lots:
            with_it = "with it" if self.redo else "without it"
            users = " and ".join(([named] if groups else []) + rows)
            who = f", {users} would fail" if users else ", the replay of the lots would fail"
            problem = f"{with_it}{who}: {self.detail}"
        elif self.reason is BlockReason.tree:
            users = " and ".join(([named] if groups else []) + rows)
            because = f", because of {users}" if users else ""
            problem = f"{self.detail}{because}"
        else:
            holders = [f"{'a row' if len(groups) == 1 else 'rows'} from {named}"] if groups else []
            holder = "holds the same unique key" if len(self.blockers) == 1 else "hold the same unique keys"
            problem = f"{' and '.join(holders + rows)} {holder}"
        stop = "" if problem.endswith("?") else "."
        return f"Cannot {verb} group {self.group_id} ({self.label}): {problem}{stop}{advice}"


