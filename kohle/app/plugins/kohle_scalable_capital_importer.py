import re
from datetime import date
from decimal import Decimal

from kohle.core.result import Result
from kohle.plugin.importer_plugin import (
    CashRow,
    ImportError,
    SecurityRow,
    StatementImporterPlugin,
    StatementRow,
    StatementUnreadable,
)

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
# The weekday is not checked against the date: a statement typed by hand
# carries typos in it, and the day, month and year are what is booked.
_DATE = re.compile(
    rf"^(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), (\d{{1,2}}) ({'|'.join(_MONTHS)}) (\d{{4}})$"
)
_AMOUNT = re.compile(r"^€(-?)((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)$")
_SHARES = re.compile(r"^(\d+(?:\.\d+)?) Shr\.$")
_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")

_CASH_KINDS = ("Deposit", "Distribution", "Interest")
_TRADE_KINDS = ("Buy", "Savings Plan")


class MissingAccountLines(ImportError):
    def __init__(self, found: int) -> None:
        super().__init__()
        self.found = found

    def __str__(self) -> str:
        return (
            "Expected two lines before the first date, the cash account and the "
            f"security account number, found {self.found}"
        )


class MalformedEntry(ImportError):
    def __init__(self, line: int, problem: str) -> None:
        super().__init__()
        self.line = line
        self.problem = problem

    def __str__(self) -> str:
        return f"Line {self.line}: {self.problem}"


def _entry(entry_date: date, block: list[tuple[int, str]]) -> Result[StatementRow, ImportError]:
    line, kind = block[0]
    if kind not in _CASH_KINDS + _TRADE_KINDS:
        expected = ", ".join(_CASH_KINDS + _TRADE_KINDS)
        return Result.err(MalformedEntry(line, f"unknown entry type {kind!r}, expected one of {expected}"))
    if len(block) < 3:
        return Result.err(MalformedEntry(line, f"{kind} needs an amount and a reference"))

    reference_line, reference = block[-1]
    if _AMOUNT.match(reference):
        return Result.err(MalformedEntry(reference_line, f"{kind} has no reference line after the amount {reference!r}"))
    amount_line, amount_text = block[-2]
    amount_match = _AMOUNT.match(amount_text)
    if amount_match is None:
        return Result.err(MalformedEntry(amount_line, f"amount {amount_text!r} is not like €12.34 or €-12.34"))
    magnitude = Decimal(amount_match.group(2).replace(",", ""))
    amount = -magnitude if amount_match.group(1) else magnitude

    shares: Decimal | None = None
    isin: str | None = None
    names: list[str] = []
    for text_line, text in block[1:-2]:
        if share_match := _SHARES.match(text):
            if shares is not None:
                return Result.err(MalformedEntry(text_line, "has two quantity lines"))
            shares = Decimal(share_match.group(1))
        elif _ISIN.match(text):
            if isin is not None:
                return Result.err(MalformedEntry(text_line, "has two ISIN lines"))
            isin = text
        else:
            names.append(text)
    name = " ".join(names)

    if kind in _CASH_KINDS:
        if shares is not None:
            return Result.err(MalformedEntry(line, f"{kind} cannot have a quantity"))
        label = name or isin or ""
        # A deposit keeps the text as printed: it is what the matching line on
        # the paying account is compared against.
        description = label or kind if kind == "Deposit" else f"{kind} {label}".strip()
        return Result.ok(
            CashRow(
                entry_date=entry_date,
                reference=reference,
                description=description,
                amount=amount,
                counterparty_name=None,
                counterparty_iban=None,
            )
        )

    if isin is None:
        return Result.err(MalformedEntry(line, f"{kind} needs a line with the ISIN"))
    if shares is None or shares == 0:
        return Result.err(MalformedEntry(line, f"{kind} needs a quantity line like '0.77 Shr.'"))
    if amount >= 0:
        return Result.err(MalformedEntry(amount_line, f"{kind} amount must be negative, got {amount_text!r}"))
    total = -amount
    return Result.ok(
        SecurityRow(
            entry_date=entry_date,
            reference=reference,
            description=f"{kind} {name or isin}",
            instrument_identifier=isin,
            quantity=shares,
            unit_price=total / shares,
            total=total,
        )
    )


class ScalableCapitalStatementImporter(StatementImporterPlugin):
    """A hand-made UTF-8 text statement of Scalable Capital Broker activity.

    The first two lines are the linked cash account and the security account
    number; kohle does not use them, the accounts come from the command line.
    Each date line such as `Friday, 4 December 2026` is followed by entries
    separated by blank lines. An entry is its type (`Deposit`, `Distribution`,
    `Interest`, `Buy` or `Savings Plan`), a name, an ISIN line for a trade, a
    quantity such as `0.77 Shr.` for a trade, the amount such as `€-100.00`
    and the reference. Buys and savings plans become trades at the printed
    amount; the other types become cash rows.
    """

    @property
    def name(self) -> str:
        return "kohle-scalable-capital"

    def import_statement(self, statement_path: str) -> Result[list[StatementRow], ImportError]:
        try:
            with open(statement_path, encoding="utf-8-sig") as statement:
                return self._parse(statement.read().splitlines())
        except (OSError, UnicodeDecodeError) as e:
            return Result.err(StatementUnreadable(statement_path, str(e)))

    def _parse(self, lines: list[str]) -> Result[list[StatementRow], ImportError]:
        header: list[str] = []
        current: date | None = None
        entries: list[tuple[date, list[tuple[int, str]]]] = []
        fresh = True

        for number, raw in enumerate(lines, 1):
            text = raw.strip()
            if date_match := _DATE.match(text):
                if len(header) != 2:
                    return Result.err(MissingAccountLines(len(header)))
                try:
                    current = date(int(date_match.group(3)), _MONTHS.index(date_match.group(2)) + 1, int(date_match.group(1)))
                except ValueError:
                    return Result.err(MalformedEntry(number, f"{text!r} is not a real date"))
                fresh = True
            elif not text:
                fresh = True
            elif current is None:
                header.append(text)
            else:
                if fresh:
                    entries.append((current, []))
                    fresh = False
                entries[-1][1].append((number, text))

        if current is None:
            return Result.err(MissingAccountLines(len(header)))
        rows: list[StatementRow] = []
        for entry_date, block in entries:
            parsed = _entry(entry_date, block)
            if parsed.is_err:
                return Result.err(parsed.unwrap_err())
            rows.append(parsed.unwrap())
        return Result.ok(rows)
