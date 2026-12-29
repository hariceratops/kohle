import os
import tempfile
import tomllib
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from pathlib import Path
from typing import assert_never

import click
from tabulate import tabulate

from kohle.app.importing import import_statement_file
from kohle.app.parsing import (
    budget_range,
    history_range,
    parse_decimal,
    parse_effective_from,
    spending_range,
)
from kohle.app.texts import (
    NO_PLUGINS,
    NO_SPENDING,
    OWN_ACCOUNTS,
    RECEIVABLES,
    budget_note,
    estimates_line,
    group_time,
    import_done_text,
    market_status,
    moved_account_text,
    net_spending_text,
    renamed_account_text,
    reverted_text,
    set_description_text,
    set_iban_text,
    share_text,
    undo_status,
)
from kohle.core.result import Result
from kohle.db.connection import ledger_mode, ledger_path
from kohle.db.schema import migrate_ledger, open_ledger, snapshot_ledger
from kohle.domain.domain_errors import (
    AccountNotFoundError,
    DeviceIsReader,
    DeviceKeyNotASetting,
    MalformedRuleFile,
    RulesChanged,
    StateNotASetting,
    UnknownDeviceKey,
)
from kohle.domain.models import (
    START,
    AccountType,
    ClassificationKind,
    RuleKind,
    UnitKind,
)
from kohle.infrastructure.device_config import (
    DEVICE_KEYS,
    DeviceConfig,
    config_dir,
    effective,
    load_device_config,
)
from kohle.plugin.plugin_manager import (
    load_calendar_plugins,
    load_plugins,
    load_price_plugins,
)
from kohle.use_cases.accounts import (
    PENDING_REMITTANCES,
    AddAccount,
    FindAccountId,
    ListAccount,
    MoveAccount,
    RenameAccount,
    SetAccountIban,
)
from kohle.use_cases.budgeting import EndCap, ListCaps, QueryBudget, SetCap
from kohle.use_cases.classification import (
    ApplyClassifyRules,
    ListUnclassified,
    PlanClassifyRules,
    Reclassify,
    RerunMove,
)
from kohle.use_cases.conditions import render_when_inline
from kohle.use_cases.journal import (
    BASE_CURRENCY,
    CrossUnitLine,
    CurrencySide,
    LineInput,
    QueryJournalByPeriod,
    RecordSimpleEntry,
    RecordSplitEntry,
    SetEntryDescription,
    Total,
)
from kohle.use_cases.ledger import init_ledger, validate_init_file
from kohle.use_cases.lots import QueryRealised, realised_gain
from kohle.use_cases.operations import (
    Change,
    GroupView,
    ListOperations,
    Redo,
    Undo,
)
from kohle.use_cases.payday import (
    ClosedPeriods,
    ListPaydayDates,
    ListPaydays,
    ObservedPaydays,
    SetPayday,
)
from kohle.use_cases.prices import (
    AlreadyStored,
    AppendPrices,
    FetchOutcome,
    Fresh,
    ListPriceTargets,
    Priced,
    SetPriceSource,
    Stale,
    Unbound,
    Unpriced,
    call_price_plugins,
)
from kohle.use_cases.remittances import (
    CompleteRemittance,
    ListPendingRemittances,
    UncompleteRemittance,
)
from kohle.use_cases.reporting import (
    DEFAULT_MAX_AGE_DAYS,
    NetWorthHistory,
    QueryPositions,
    QueryValuedBalance,
    Subtotal,
    ValuedBalance,
    ValuedNetWorth,
    ValuedRow,
    at_market,
    fifo_cost,
    gain_percent,
    row_kind,
    summarise,
    unrealised_gain,
)
from kohle.use_cases.rules import (
    ApplyRuleFile,
    PlanRuleFile,
    RulePlan,
    ShowRules,
)
from kohle.use_cases.sampling import ListSamplingRules, Role, SetSamplingRules
from kohle.use_cases.settings import ListSettings, SetSettings
from kohle.use_cases.spending import QuerySpending
from kohle.use_cases.splitting import (
    AddSplitGroup,
    FindSplitGroupId,
    PersonShare,
    RenameSplitGroup,
    SettleUp,
    SplitImportedEntry,
    UnsplitEntry,
    WhoOwesWhat,
    WhoOwesWhatByGroup,
)
from kohle.use_cases.transfers import (
    JoinTransfer,
    ListUnmirroredTransfers,
    UnjoinTransfer,
)
from kohle.use_cases.units import AddUnit, FindUnitId, ListUnits, RenameUnit
from kohle.use_cases.workday_calendar import ListWorkdayCalendar, SetWorkdayCalendar


class DecimalParamType(click.ParamType):
    name = "decimal"

    def convert(self, value, param, ctx):
        parsed = parse_decimal("value", value)
        if parsed.is_err:
            self.fail(parsed.unwrap_err().problem, param, ctx)
        return parsed.unwrap()


DECIMAL = DecimalParamType()


class EffectiveFromType(click.ParamType):
    name = "start|YYYY-MM-DD"

    def convert(self, value, param, ctx):
        parsed = parse_effective_from("from", value)
        if parsed.is_err:
            self.fail(parsed.unwrap_err().problem, param, ctx)
        return parsed.unwrap()


EFFECTIVE_FROM = EffectiveFromType()

MAX_AGE_DAYS = click.option(
    "--max-age-days", type=click.IntRange(min=0), default=DEFAULT_MAX_AGE_DAYS, show_default=True,
    help="Days a close stays fresh; older closes are marked stale",
)


def _parse_line(raw: str) -> LineInput:
    fields = raw.split(":")
    if len(fields) not in (5, 6):
        raise click.BadParameter(f"{raw!r} does not split into ACCOUNT:QUANTITY:UNIT:PRICE:SIDE[:CURRENCY]")
    account_name, quantity_str, unit_identifier, price_str, side = fields[:5]
    price_currency = fields[5] if len(fields) == 6 else None

    try:
        quantity = Decimal(quantity_str)
    except InvalidOperation:
        raise click.BadParameter(f"{raw!r}: {quantity_str!r} is not a valid decimal quantity") from None

    is_total = price_str.startswith("=")
    try:
        unit_price = Decimal(price_str.removeprefix("="))
    except InvalidOperation:
        raise click.BadParameter(f"{raw!r}: {price_str!r} is not a valid decimal price") from None
    if is_total and (quantity <= 0 or unit_price <= 0):
        raise click.BadParameter(f"{raw!r}: a total needs a quantity and a total above 0")

    if side not in ("debit", "credit"):
        raise click.BadParameter(f"{raw!r}: {side!r} must be 'debit' or 'credit'")

    return LineInput(
        account_name,
        quantity,
        unit_identifier,
        Total(unit_price) if is_total else unit_price,
        is_debit=side == "debit",
        price_currency=price_currency,
    )


def _parse_lines(ctx, param, values: tuple[str, ...]) -> list[LineInput]:
    return [_parse_line(value) for value in values]


def _parse_share(raw: str) -> PersonShare:
    name, _, quantity_str = raw.rpartition(":")
    if not name:
        raise click.BadParameter(f"{raw!r} does not split into NAME:QUANTITY")
    try:
        quantity = Decimal(quantity_str)
    except InvalidOperation:
        raise click.BadParameter(f"{raw!r}: {quantity_str!r} is not a valid decimal quantity") from None
    return PersonShare(name, quantity)


def _parse_shares(ctx, param, values: tuple[str, ...]) -> list[PersonShare]:
    return [_parse_share(value) for value in values]


def _tree_label(name: str, depth: int, has_children: bool) -> str:
    label = f"{name}/" if has_children else name
    connector = "|  " * (depth - 1) + "|- " if depth else ""
    return f"{connector}{label}"


def _account_tree_rows(accounts: list, root_name: str | None = None) -> list[dict]:
    """Flatten accounts into tabulate rows shaped like a tree.

    Built from `parent_id`, never from `Account.children`: `children` is a
    lazy relationship and the session is closed by the time the CLI holds
    these objects, so touching it raises `DetachedInstanceError`.
    """
    children_by_parent: dict[int | None, list] = {}
    for account in accounts:
        children_by_parent.setdefault(account.parent_id, []).append(account)
    for children in children_by_parent.values():
        children.sort(key=lambda a: a.name)

    if root_name is None:
        roots = children_by_parent.get(None, [])
    else:
        roots = [a for a in accounts if a.name == root_name]

    rows: list[dict] = []

    def walk(account, depth: int) -> None:
        children = children_by_parent.get(account.id, [])
        rows.append({"account": _tree_label(account.name, depth, bool(children)), "type": account.type.name, "iban": account.iban or "-"})
        for child in children:
            walk(child, depth + 1)

    for root in roots:
        walk(root, 0)

    return rows


_DEVICE_CONFIG = "kohle.device_config"
pass_device_config = click.decorators.pass_meta_key(
    _DEVICE_CONFIG, doc_description="the device config read for this command"
)


class _KohleCommand(click.Command):
    """Reads config.toml, then opens and checks the ledger, before the body
    runs. Both happen in invoke because Click runs the group callback before
    parsing the subcommand's arguments, and `<command> --help` must work with
    a bad config file or no ledger. opens_ledger=False means the hook does not
    open the ledger: the command either needs none (config list, config get) or
    opens it through kohle/db (init, migrate, snapshot).
    A factory injected through obj (tests) is the caller's schema, unchecked;
    the config file is read regardless. `writes` is required so that no command
    is classified by default; a writes=True command is refused on a reader
    before its body (and so before any plugin or network call) runs."""

    def __init__(self, *args, writes: bool, opens_ledger: bool = True, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.writes = writes
        self.opens_ledger = opens_ledger

    def invoke(self, ctx: click.Context) -> object:
        loaded = load_device_config()
        if loaded.is_err:
            raise click.ClickException(str(loaded.unwrap_err()))
        config = loaded.unwrap()
        ctx.meta[_DEVICE_CONFIG] = config
        mode = ledger_mode(config)
        if self.writes and mode == "reader":
            raise click.ClickException(str(DeviceIsReader(config.path)))
        if self.opens_ledger and ctx.obj is None:
            opened = open_ledger(ledger_path(config), mode)
            if opened.is_err:
                raise click.ClickException(str(opened.unwrap_err()))
            ctx.obj = opened.unwrap()
        return super().invoke(ctx)


# Old flat names, refused at resolution until the January rollout deletes this
# block and _KohleGroup.resolve_command. Values are the spec mapping's "New"
# cells verbatim (dev/specs/cli-command-naming.md); tests check them row for row.
RENAMED_COMMANDS: dict[str, str] = {
    "list-config": "config list",
    "get-config": "config get",
    "list-settings": "setting list",
    "set-setting": "setting set",
    "add-account": "account add",
    "list-accounts": "account list [ACCOUNT]",
    "rename-account": "account rename",
    "move-account": "account move",
    "set-account-iban": "account set-iban",
    "add-unit": "unit add",
    "list-units": "unit list",
    "rename-unit": "unit rename",
    "fetch-prices": "price fetch",
    "set-price-source": "price set-source",
    "list-importer-plugins": "plugin list",
    "entries-in-period": "ledger-entries list ACCOUNT --from --to",
    "set-entry-description": "ledger-entries set-description",
    "reclassify": "ledger-entries reclassify",
    "split-line": "ledger-entries split",
    "unsplit-line": "ledger-entries unsplit",
    "list-unclassified": "ledger-entries list-unclassified",
    "import-statement": "import",
    "list-operations": "history",
    "show-rules": "classification-rules show",
    "apply-rules": "classification-rules load FILE",
    "edit-rules": "classification-rules edit",
    "classify-rules": "classification-rules run",
    "join-transfer": "transfer join",
    "unjoin-transfer": "transfer unjoin",
    "list-unmirrored-transfers": "transfer list-unmirrored",
    "complete-remittance": "remittance complete",
    "uncomplete-remittance": "remittance uncomplete",
    "list-pending-remittances": "remittance list-pending",
    "add-group": "split-group add",
    "rename-group": "split-group rename",
    "balance": "report balance",
    "net-worth": "report net-worth",
    "net-worth-history": "report net-worth-history",
    "positions": "report open-positions",
    "realised": "report realised-gains",
    "budget": "report budget",
    "spending": "report spending",
    "who-owes-what": "report owed",
    "settle-up": "report settle-up",
    "list-caps": "spending-cap list",
    "set-cap": "spending-cap set",
    "end-cap": "spending-cap end",
    "list-states": "workday-calendar list",
    "move-state": "workday-calendar set --from",
    "list-sampling-rules": "net-worth-sampling list",
    "set-sampling-rules": "net-worth-sampling set",
}
REMOVED_COMMANDS: dict[str, str] = {
    "list-child-accounts": "account list ACCOUNT",
}


def _old_name_error(name: str) -> click.ClickException | None:
    if name in RENAMED_COMMANDS:
        return click.ClickException(f"`{name}` was renamed to `kohle-cli {RENAMED_COMMANDS[name]}`")
    if name in REMOVED_COMMANDS:
        return click.ClickException(f"`{name}` was removed; use `kohle-cli {REMOVED_COMMANDS[name]}`")
    return None


class _KohleGroup(click.Group):
    """`group_class = type` makes `@group.group()` build another _KohleGroup,
    so every leaf anywhere in the tree is a _KohleCommand. A group itself
    reads no config and opens no ledger: that all stays in the leaf's invoke,
    which is what keeps `--help` at every level working with a bad config
    file or no ledger."""

    command_class = _KohleCommand
    group_class = type

    def resolve_command(self, ctx: click.Context, args: list[str]):
        # Top level only: several old top-level names are also new subcommand names.
        if ctx.parent is None and (refusal := _old_name_error(args[0])) is not None:
            raise refusal
        return super().resolve_command(ctx, args)


@click.group(cls=_KohleGroup)
def cli() -> None:
    """Record and query a double-entry ledger of accounts, units and entries."""


@cli.group(name="config")
def config_group() -> None:
    """This device's config file, config.toml.

    kohle never writes this file. Settings stored in the ledger are under
    `kohle-cli setting`.
    """


@cli.group(name="setting")
def setting_group() -> None:
    """Settings stored in the ledger.

    This device's own config file, config.toml, is under `kohle-cli config`.
    """


@cli.group(name="account")
def account_group() -> None:
    """Accounts: add, list, rename, move and set the IBAN."""


@cli.group(name="unit")
def unit_group() -> None:
    """Units: currencies and securities."""


@cli.group(name="price")
def price_group() -> None:
    """Prices of units: fetch them and set where they come from."""


@cli.group(name="plugin")
def plugin_group() -> None:
    """Installed plugins."""


@cli.group(name="ledger-entries")
def ledger_entries_group() -> None:
    """Entries recorded in the ledger: list, describe, reclassify and split."""


@cli.group(name="classification-rules")
def classification_rules_group() -> None:
    """Rules that classify entries: show, load, edit and run."""


@cli.group(name="transfer")
def transfer_group() -> None:
    """Transfers between your own accounts: join and unjoin."""


@cli.group(name="remittance")
def remittance_group() -> None:
    """Remittances that wait for their other half."""


@cli.group(name="split-group")
def split_group_group() -> None:
    """Split groups, such as a trip."""


@cli.group(name="report")
def report_group() -> None:
    """Reports: balances, net worth, positions, gains, budget, spending and who owes what."""


@cli.group(name="spending-cap")
def spending_cap_group() -> None:
    """Spending caps on expense accounts."""


@cli.group(name="payday")
def payday_group() -> None:
    """Payday: the dated rule your pay follows."""


@cli.group(name="workday-calendar")
def workday_calendar_group() -> None:
    """The employer's payroll calendar that decides workdays."""


@cli.group(name="net-worth-sampling")
def net_worth_sampling_group() -> None:
    """The rules that choose which dates the net-worth history samples."""


def _init_file_path() -> Path:
    return config_dir() / "init.toml"


def _read_init_file(path: Path) -> dict[str, object]:
    try:
        with path.open("rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        raise click.ClickException(
            f'no init file at {path}; create it with a line such as workday-calendar = "DE-BW"'
        ) from None
    except tomllib.TOMLDecodeError as e:
        raise click.ClickException(f"{path}: {e}") from None


@cli.command(name="init", opens_ledger=False, writes=True)
@pass_device_config
def init_cmd(config: DeviceConfig) -> None:
    """Create the ledger and its settings from the init file."""
    rc = _init_file_path()
    raw = _read_init_file(rc)
    validated = validate_init_file(raw, load_calendar_plugins())
    if validated.is_err:
        raise click.ClickException(f"{rc}: {validated.unwrap_err()}")
    res = init_ledger(ledger_path(config), validated.unwrap())
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    done = res.unwrap()
    if done.created:
        click.echo(f"Initialized ledger at {done.path}, revision {done.revision}")
    else:
        click.echo(f"already initialized at {done.path}, revision {done.revision}")


@cli.command(name="migrate", opens_ledger=False, writes=True)
@pass_device_config
def migrate_cmd(config: DeviceConfig) -> None:
    """Upgrade the ledger to the current schema."""
    path = ledger_path(config)
    res = migrate_ledger(path)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    m = res.unwrap()
    if m.before == m.after:
        click.echo(f"ledger at {path} is already at revision {m.after}")
    else:
        click.echo(f"Migrated ledger at {path} from revision {m.before or 'none'} to {m.after}")


@cli.command(name="snapshot", opens_ledger=False, writes=False)
@click.argument("dest", type=click.Path(path_type=Path))
@pass_device_config
def snapshot_cmd(config: DeviceConfig, dest: Path) -> None:
    """Copy the ledger to DEST as a consistent snapshot."""
    path = ledger_path(config)
    res = snapshot_ledger(path, ledger_mode(config), dest)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Wrote a snapshot of {path} to {dest}")


def _with_source(value: object, source: str) -> str:
    return f"{value}  ({source})"


@config_group.command(name="list", opens_ledger=False, writes=False)
@pass_device_config
def config_list_cmd(config: DeviceConfig) -> None:
    """List the device settings with where each value comes from."""
    for key in DEVICE_KEYS:
        e = effective(config, key)
        click.echo(f"{key} = {_with_source(e.value, e.source)}")
    click.echo()
    click.echo(f"file: {config.path}{'' if config.found else ' (not found)'}")


@config_group.command(name="get", opens_ledger=False, writes=False)
@click.argument("key")
@pass_device_config
def config_get_cmd(config: DeviceConfig, key: str) -> None:
    """Print the effective value of one device setting."""
    if key not in DEVICE_KEYS:
        raise click.ClickException(str(UnknownDeviceKey(key, list(DEVICE_KEYS))))
    click.echo(str(effective(config, key).value))


@setting_group.command(name="list", writes=False)
@pass_device_config
@click.pass_obj
def setting_list_cmd(make_session, config: DeviceConfig):
    """List the ledger settings."""
    res = ListSettings(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    report = res.unwrap()
    for key, value in report.values.items():
        click.echo(f"{key} = {'(unset)' if value is None else value}")
    click.echo()
    ledger = report.ledger and _with_source(report.ledger, effective(config, "ledger.path").source)
    click.echo(f"ledger:   {ledger or '(in memory)'}")
    click.echo(f"revision: {report.revision or '(none)'}")


@setting_group.command(name="set", writes=True)
@click.argument("key")
@click.argument("value")
@pass_device_config
@click.pass_obj
def setting_set_cmd(make_session, config: DeviceConfig, key: str, value: str):
    """Set a ledger setting."""
    if key in DEVICE_KEYS:
        raise click.ClickException(str(DeviceKeyNotASetting(key, config.path)))
    if key == "state":
        raise click.ClickException(str(StateNotASetting()))
    res = SetSettings(make_session()).execute({key: value})
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Set {key} to {value}")


@workday_calendar_group.command(name="set", writes=True)
@click.option("--from", "effective_from", type=EFFECTIVE_FROM, required=True,
              help="start or YYYY-MM-DD: the first day the calendar applies")
@click.argument("code")
@click.pass_obj
def workday_calendar_set_cmd(make_session, effective_from: date, code: str):
    """Set the employer's (payroll) calendar from a given date.

    CODE is a country (DE) or an ISO 3166-2 subdivision (DE-BY). It is the
    calendar of the employer that pays you, not of where you live.
    """
    res = SetWorkdayCalendar(make_session()).execute(effective_from, code, calendars=load_calendar_plugins())
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    label = "start" if effective_from == START else effective_from.isoformat()
    click.echo(f"Set workday calendar from {label} to {res.unwrap().code}")


@workday_calendar_group.command(name="list", writes=False)
@click.pass_obj
def workday_calendar_list_cmd(make_session):
    """List the workday calendars and the dates they take effect."""
    res = ListWorkdayCalendar(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    entries = res.unwrap()
    if not entries:
        click.echo("No workday calendar recorded; run `kohle-cli workday-calendar set --from start <code>`")
        return
    rows = [
        {"from": "start" if e.effective_from == START else e.effective_from, "calendar": e.code}
        for e in entries
    ]
    click.echo(tabulate(rows, headers="keys"))


@payday_group.command(name="set", writes=True)
@click.option("--from", "effective_from", type=EFFECTIVE_FROM, required=True,
              help="start or YYYY-MM-DD: the first day the rule applies")
@click.option("--employer", default=None, help="A label for the employer; it changes nothing")
@click.option("--account", default=None,
              help="The income account your salary is credited to; its credits set the paydays")
@click.argument("rule")
@click.pass_obj
def payday_set_cmd(make_session, effective_from: date, employer: str | None, account: str | None, rule: str):
    """Set the rule payday follows from a given date.

    RULE is a recurrence such as "last workday" or "last thu". Setting a date
    that already has an entry replaces it, employer and account included.
    """
    res = SetPayday(make_session()).execute(effective_from, rule, employer, account)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    entry = res.unwrap()
    label = "start" if effective_from == START else effective_from.isoformat()
    suffix = f", employer {entry.employer}" if entry.employer is not None else ""
    suffix += f", account {account}" if account is not None else ""
    click.echo(f"Set payday from {label}: {entry.rule}{suffix}")


@payday_group.command(name="list", writes=False)
@click.pass_obj
def payday_list_cmd(make_session):
    """List the payday rules and the dates they take effect."""
    res = ListPaydays(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    entries = res.unwrap()
    if not entries:
        click.echo('No payday recorded; run `kohle-cli payday set --from start "<rule>"`')
        return
    rows = [
        {
            "from": "start" if e.effective_from == START else e.effective_from,
            "rule": e.rule,
            "employer": e.employer if e.employer is not None else "-",
            "account": e.account.name if e.account is not None else "-",
        }
        for e in entries
    ]
    click.echo(tabulate(rows, headers="keys"))


@payday_group.command(name="dates", writes=False)
@click.option(
    "--from", "start", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="List paydays from this date; defaults to 1 January of --to's year",
)
@click.option(
    "--to", "end", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="List paydays up to this date, not after today; defaults to today",
)
@click.pass_obj
def payday_dates_cmd(make_session, start, end):
    """List paydays in a range: observed, from the rule, and the next forecast."""
    today = date.today()  # noqa: DTZ011 - the user's local date, by design
    window = budget_range(start.date() if start else None, end.date() if end else None, today)
    if window.is_err:
        err = window.unwrap_err()
        raise click.BadParameter(err.problem, param_hint=f"--{err.field}")
    start_date, end_date = window.unwrap()
    res = ListPaydayDates(make_session()).execute(start_date, end_date, today, calendars=load_calendar_plugins())
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    found = res.unwrap()
    if not found:
        click.echo(f"No payday from {start_date} to {end_date}")
        return
    rows = [{"date": p.on, "source": p.source.value, "stands for": p.stands_for} for p in found]
    click.echo(tabulate(rows, headers="keys"))


@spending_cap_group.command(name="set", writes=True)
@click.option("--from", "effective_from", type=click.DateTime(formats=["%Y-%m-%d"]), required=True,
              help="YYYY-MM-DD: the first day the cap applies")
@click.argument("account")
@click.argument("amount", type=DECIMAL)
@click.argument("rule")
@click.pass_obj
def spending_cap_set_cmd(make_session, effective_from: datetime, account: str, amount: Decimal, rule: str):
    """Set a spending cap on an account, from a given date."""
    res = SetCap(make_session()).execute(account, amount, rule, effective_from.date())
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    entry = res.unwrap()
    click.echo(f"Set cap on {account} from {entry.effective_from.isoformat()}: {entry.amount:.2f}, {entry.rule}")


@spending_cap_group.command(name="end", writes=True)
@click.option("--from", "effective_from", type=click.DateTime(formats=["%Y-%m-%d"]), required=True,
              help="YYYY-MM-DD: the first day with no cap")
@click.argument("account")
@click.pass_obj
def spending_cap_end_cmd(make_session, effective_from: datetime, account: str):
    """End an account's spending cap from a given date."""
    res = EndCap(make_session()).execute(account, effective_from.date())
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Ended cap on {account} from {res.unwrap().effective_from.isoformat()}")


@spending_cap_group.command(name="list", writes=False)
@click.pass_obj
def spending_cap_list_cmd(make_session):
    """List the spending caps."""
    res = ListCaps(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    entries = res.unwrap()
    if not entries:
        click.echo('No caps; set one with `kohle-cli spending-cap set <account> <amount> "<rule>" --from YYYY-MM-DD`')
        return
    rows = [
        {
            "account": e.account.name,
            "from": e.effective_from,
            "cap": e.amount,
            "rule": "no cap" if e.rule is None else e.rule,
        }
        for e in entries
    ]
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f", missingval="-"))


@net_worth_sampling_group.command(name="set", writes=True)
@click.argument("rules")
@click.pass_obj
def net_worth_sampling_set_cmd(make_session, rules: str):
    """Set the rules that choose which dates the history samples."""
    res = SetSamplingRules(make_session()).execute(rules)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Set sampling rules to {res.unwrap()}")


@net_worth_sampling_group.command(name="list", writes=False)
@click.pass_obj
def net_worth_sampling_list_cmd(make_session):
    """List the history sampling rules."""
    res = ListSamplingRules(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(res.unwrap())


@account_group.command(name="add", writes=True)
@click.argument("name")
@click.option("--type", "account_type", type=click.Choice([t.name for t in AccountType]), default="expense")
@click.option("--iban", default=None)
@click.option("--parent", default=None, help="Name of the parent account, for virtual sub-accounts")
@click.pass_obj
def account_add_cmd(make_session, name: str, account_type: str, iban: str | None, parent: str | None):
    """Add an account."""
    add_account = AddAccount(make_session())
    res = add_account.execute(name, AccountType[account_type], iban, parent)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Added account {name} ({account_type}) with id {res.unwrap().id}")


def _looked_up[E: Exception](found: Result[int, E]) -> int:
    if found.is_err:
        raise click.ClickException(str(found.unwrap_err()))
    return found.unwrap()


@account_group.command(name="rename", writes=True)
@click.argument("old")
@click.argument("new")
@click.pass_obj
def account_rename_cmd(make_session, old: str, new: str):
    """Rename an account."""
    account_id = _looked_up(FindAccountId(make_session()).execute(old))
    res = RenameAccount(make_session()).execute(account_id, new)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(renamed_account_text(res.unwrap()))


@account_group.command(name="set-iban", writes=True)
@click.argument("account")
@click.argument("iban", required=False)
@click.option("--clear", is_flag=True, help="Remove the IBAN")
@click.pass_obj
def account_set_iban_cmd(make_session, account: str, iban: str | None, clear: bool):
    """Set or clear an account's IBAN."""
    if clear == (iban is not None):
        raise click.BadParameter("give exactly one of IBAN and --clear")
    account_id = _looked_up(FindAccountId(make_session()).execute(account))
    res = SetAccountIban(make_session()).execute(account_id, iban)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(set_iban_text(account, res.unwrap()))


@account_group.command(name="move", writes=True)
@click.argument("account")
@click.argument("parent", required=False)
@click.option("--top-level", is_flag=True, help="Take the account out from under its parent")
@click.pass_obj
def account_move_cmd(make_session, account: str, parent: str | None, top_level: bool):
    """Move an account under another parent, or to the top level."""
    if top_level == (parent is not None):
        raise click.BadParameter("give exactly one of PARENT and --top-level")
    account_id = _looked_up(FindAccountId(make_session()).execute(account))
    parent_id = None if parent is None else _looked_up(FindAccountId(make_session()).execute(parent))
    res = MoveAccount(make_session()).execute(account_id, parent_id)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(moved_account_text(account, parent, res.unwrap().changed))


@account_group.command(name="list", writes=False)
@click.argument("account", required=False)
@click.pass_obj
def account_list_cmd(make_session, account: str | None):
    """List the accounts as a tree, or one account and its sub-accounts."""
    list_accounts = ListAccount(make_session())
    res = list_accounts.execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))

    accounts = res.unwrap()
    if account is not None and not any(a.name == account for a in accounts):
        raise click.ClickException(str(AccountNotFoundError(account)))

    rows = _account_tree_rows(accounts, account)
    if not rows:
        click.echo("No accounts")
        return
    click.echo(tabulate(rows, headers="keys"))


@unit_group.command(name="add", writes=True)
@click.argument("identifier")
@click.argument("name")
@click.option("--kind", type=click.Choice([k.name for k in UnitKind]), default="security")
@click.pass_obj
def unit_add_cmd(make_session, identifier: str, name: str, kind: str):
    """Add a unit, such as a currency or a security."""
    add_unit = AddUnit(make_session())
    res = add_unit.execute(identifier, name, UnitKind[kind])
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Added unit {identifier} ({kind}) with id {res.unwrap().id}")


@unit_group.command(name="rename", writes=True)
@click.argument("identifier")
@click.argument("name")
@click.pass_obj
def unit_rename_cmd(make_session, identifier: str, name: str):
    """Change a unit's display name."""
    unit_id = _looked_up(FindUnitId(make_session()).execute(identifier))
    res = RenameUnit(make_session()).execute(unit_id, name)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    edited = res.unwrap()
    if not edited.changed:
        click.echo(f"Unit {identifier} is already named {edited.after}; nothing changed")
        return
    click.echo(f"Renamed unit {identifier} to {edited.after}")


@unit_group.command(name="list", writes=False)
@click.pass_obj
def unit_list_cmd(make_session):
    """List the units."""
    list_units = ListUnits(make_session())
    res = list_units.execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    for u in res.unwrap():
        click.echo(f"{u.id}: {u.identifier} ({u.kind.name}) {u.name}")


@plugin_group.command(name="list", writes=False)
def plugin_list_cmd():
    """List the installed statement importer plugins."""
    plugins = load_plugins()

    if not plugins:
        click.echo(NO_PLUGINS)
        return
    for name in plugins:
        click.echo(name)


@cli.command(name="import", writes=True)
@click.argument("plugin_name", required=True)
@click.argument("cash_account")
@click.argument("instrument_account", nargs=-1, metavar="[INSTRUMENT_ACCOUNT]")
@click.argument("statement_file", type=click.Path(exists=True))
@click.pass_obj
def import_cmd(
    make_session, plugin_name: str, cash_account: str, instrument_account: tuple[str, ...], statement_file
):
    """Import a statement file through an importer plugin."""
    if len(instrument_account) > 1:
        raise click.BadParameter("at most one INSTRUMENT_ACCOUNT may be given", param_hint="INSTRUMENT_ACCOUNT")

    observed_before = ObservedPaydays(make_session()).execute()
    res = import_statement_file(
        make_session,
        load_plugins(),
        plugin_name,
        statement_file,
        cash_account,
        instrument_account[0] if instrument_account else None,
    )
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    count = res.unwrap()
    click.echo(import_done_text(count))
    # The import has committed: a payday that cannot be derived leaves the line out and the exit code alone.
    if observed_before.is_ok and count > 0:
        closed = ClosedPeriods(make_session()).execute(observed_before.unwrap(), calendars=load_calendar_plugins())
        for c in closed.unwrap_or([]):
            click.echo(f"Payday {c.payday} ({c.account}): period {c.start} – {c.end} closed")


@cli.command(writes=True)
@click.argument("entry_date", type=click.DateTime(formats=["%Y-%m-%d"]))
@click.argument("description")
@click.argument("quantity", type=DECIMAL)
@click.option("--from", "from_account", required=True, help="Account to credit")
@click.option("--to", "to_account", required=True, help="Account to debit")
@click.option("--from-unit", default=None, help="Non-base unit carried by the credit side")
@click.option("--from-price", type=DECIMAL, default=None, help="Price of --from-unit")
@click.option("--to-unit", default=None, help="Non-base unit carried by the debit side")
@click.option("--to-price", type=DECIMAL, default=None, help="Price of --to-unit")
@click.option(
    "--total", type=DECIMAL, default=None,
    help="What the --from-unit / --to-unit quantity cost or fetched, in euros or in --currency, instead of a price",
)
@click.option(
    "--currency", default=None,
    help="A currency other than EUR that pays for the entry; --to-unit's price or total is stated in it",
)
@click.option(
    "--rate", type=DECIMAL, default=None,
    help="Euros per unit of --currency, for the currency arriving; needed when it arrives from outside",
)
@click.pass_obj
def record_cmd(
    make_session,
    entry_date,
    description: str,
    quantity: Decimal,
    from_account: str,
    to_account: str,
    from_unit: str | None,
    from_price: Decimal | None,
    to_unit: str | None,
    to_price: Decimal | None,
    total: Decimal | None,
    currency: str | None,
    rate: Decimal | None,
):
    """Record a two-line entry moving a quantity between accounts."""
    if from_unit and to_unit:
        raise click.BadParameter("only one of --from-unit / --to-unit may be given")
    if from_price is not None and from_unit is None:
        raise click.BadParameter("--from-price requires --from-unit")
    if to_price is not None and to_unit is None:
        raise click.BadParameter("--to-price requires --to-unit")

    if total is not None:
        if from_unit is None and to_unit is None:
            raise click.BadParameter("--total requires --from-unit or --to-unit")
        if from_price is not None or to_price is not None:
            raise click.BadParameter("--total cannot be combined with --from-price or --to-price")
        if quantity <= 0 or total <= 0:
            raise click.BadParameter("QUANTITY and --total must be above 0 with --total")

    if rate is not None:
        if currency is None:
            raise click.BadParameter("--rate requires --currency")
        if to_unit is not None:
            raise click.BadParameter("--rate cannot be combined with --to-unit: a purchase is costed from the lots")
        if rate <= 0:
            raise click.BadParameter("--rate must be above 0")
    if from_unit is not None and currency is not None and rate is None:
        raise click.BadParameter("--currency with --from-unit is a sale for a currency and needs --rate")

    currency_side = None
    if currency is not None:
        if currency == BASE_CURRENCY:
            raise click.BadParameter(f"--currency {BASE_CURRENCY} is the default and needs no flag")
        if currency == from_unit or currency == to_unit:
            raise click.BadParameter("--currency must differ from the unit flag's unit")
        if quantity <= 0:
            raise click.BadParameter("QUANTITY must be above 0 with --currency")
        currency_side = CurrencySide(currency, rate)

    cross = None
    if from_unit is not None:
        price = Total(total) if total is not None else from_price
        if price is None:
            raise click.BadParameter("--from-unit requires --from-price")
        cross = CrossUnitLine(from_unit, price, is_debit=False)
    elif to_unit is not None:
        price = Total(total) if total is not None else to_price
        if price is None:
            raise click.BadParameter("--to-unit requires --to-price")
        cross = CrossUnitLine(to_unit, price, is_debit=True)

    record = RecordSimpleEntry(make_session())
    res = record.execute(entry_date.date(), description, quantity, from_account, to_account, cross, currency_side)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    at_rate = f" at {rate} {BASE_CURRENCY}" if rate is not None else ""
    if cross is None:
        click.echo(
            f"Recorded {quantity} {currency or BASE_CURRENCY}{at_rate}: credited {from_account}, debited {to_account}"
        )
    elif isinstance(cross.price, Total):
        click.echo(
            f"Recorded {quantity} {cross.identifier} for {cross.price.amount} {currency or BASE_CURRENCY}{at_rate}: "
            f"credited {from_account}, debited {to_account}"
        )
    else:
        in_currency = f" {currency}" if currency else ""
        click.echo(
            f"Recorded {quantity} {cross.identifier} @ {cross.price}{in_currency}{at_rate}: "
            f"credited {from_account}, debited {to_account}"
        )


@cli.command(writes=True)
@click.argument("entry_date", type=click.DateTime(formats=["%Y-%m-%d"]))
@click.argument("description")
@click.option(
    "--line",
    "lines",
    multiple=True,
    callback=_parse_lines,
    help="ACCOUNT:QUANTITY:UNIT:PRICE:SIDE[:CURRENCY], repeatable, one per journal line; SIDE is debit or credit, PRICE may be =TOTAL, CURRENCY is the price currency (default EUR)",
)
@click.pass_obj
def record_split_cmd(make_session, entry_date, description: str, lines: list[LineInput]):
    """Record an entry with several lines."""
    record = RecordSplitEntry(make_session())
    res = record.execute(entry_date.date(), description, lines)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    entry = res.unwrap()
    click.echo(f"Recorded entry with {len(entry.lines)} lines")


@ledger_entries_group.command(name="set-description", writes=True)
@click.argument("entry", type=int)
@click.argument("description")
@click.pass_obj
def ledger_entries_set_description_cmd(make_session, entry: int, description: str):
    """Change the description of an entry that was not imported."""
    res = SetEntryDescription(make_session()).execute(entry, description)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(set_description_text(entry, res.unwrap()))


@ledger_entries_group.command(name="list", writes=False)
@click.argument("account_name")
@click.option("--from", "start", type=click.DateTime(formats=["%Y-%m-%d"]), required=True, help="First date, YYYY-MM-DD")
@click.option("--to", "end", type=click.DateTime(formats=["%Y-%m-%d"]), required=True, help="Last date, YYYY-MM-DD")
@click.pass_obj
def ledger_entries_list_cmd(make_session, account_name, start, end):
    """List an account's entries between two dates."""
    query = QueryJournalByPeriod(make_session())
    res = query.execute(account_name, start.date(), end.date())
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    lines = res.unwrap()
    priced = any(line.price_unit is not None for line in lines)
    rows = [
        {
            # First column, matching ledger-entries list-unclassified: it is
            # ledger-entries split's handle onto the line, and
            # ledger-entries list is otherwise the
            # only place a classified-away line's id can be read at all
            # (design §4.1).
            "entry_id": line.entry_id,
            "date": line.entry_date,
            "description": line.description,
            "counterparty": line.counterparty or "-",
            "side": "dr" if line.is_debit else "cr",
            "quantity": line.quantity,
            "unit": line.unit,
            "value": line.value,
            **({"priced in": line.price_unit or BASE_CURRENCY} if priced else {}),
        }
        for line in lines
    ]
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f"))


@report_group.command(name="balance", writes=False)
@click.argument("account_name")
@MAX_AGE_DAYS
@click.pass_obj
def report_balance_cmd(make_session, account_name: str, max_age_days: int):
    """Show an account's balance valued in the base unit."""
    res = QueryValuedBalance(make_session()).execute(account_name, date.today(), max_age_days)  # noqa: DTZ011 - the user's local date, by design
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    valued = res.unwrap()
    if not valued:
        click.echo("No holdings")
        return
    rows = [
        {
            "unit": v.balance.unit_identifier,
            "quantity": v.balance.quantity,
            **_market_columns(v),
            "average cost": v.balance.average_cost,
        }
        for v in valued
    ]
    if len(valued) == 1 and valued[0].balance.unit_identifier == BASE_CURRENCY:
        rows.append({
            "unit": "Total (base currency)",
            "quantity": valued[0].balance.quantity,
            **_market_columns(valued[0]),
            "average cost": None,
        })
    # missingval renders None as "-" without putting a str into the
    # column: a str in an otherwise-Decimal column makes tabulate treat
    # the whole column as non-numeric, silently disabling floatfmt for
    # every other row in it (not just the one with the missing value).
    click.echo(_market_table(rows, [*valued, *[None] * (len(rows) - len(valued))]))
    # Gated on `holdings`, not on "any non-base row": a sold-out security is a
    # non-base row but not a holding. The total sums `valued`, never `rows`,
    # so the restatement row cannot be counted.
    summary = summarise(valued)
    if summary.holdings > 0:
        click.echo(f"\nMarket value: {at_market(valued):.2f}")
        click.echo(estimates_line(summary))


_CHANGE_VERBS = {"create": "created", "update": "updated", "delete": "deleted", "restore": "restored"}


def _value_text(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, Decimal):
        return f"{value.normalize():f}"
    if isinstance(value, Enum):
        return value.value
    return str(value)


def _change_text(change: Change) -> str:
    if change.field is not None:
        return (
            f"{change.entity_type} {change.entity_id}: {change.field} "
            f"{_value_text(change.before)} → {_value_text(change.after)}"
        )
    return f"{change.entity_type} {change.entity_id} {_CHANGE_VERBS[change.action]}"


def _operation_rows(group: GroupView) -> list[dict]:
    """One row per change, with the group's own columns on its first row only."""
    heading = {
        "group": group.group_id,
        "time": group_time(group),
        "label": group.label or "",
        "undo": undo_status(group),
    }
    # None, not "": an empty string would turn the numeric group column into
    # text and cost it its right alignment.
    return [
        {**(heading if position == 0 else dict.fromkeys(heading)), "change": _change_text(change)}
        for position, change in enumerate(group.changes)
    ]


@cli.command(name="history", writes=False)
@click.pass_obj
def history_cmd(make_session):
    """List the operations recorded in the ledger."""
    list_operations = ListOperations(make_session())
    res = list_operations.execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    rows = [row for group in res.unwrap() for row in _operation_rows(group)]
    if not rows:
        click.echo("No operations")
        return
    click.echo(tabulate(rows, headers="keys"))


@cli.command(writes=True)
@click.argument("group", type=click.IntRange(min=1), required=False)
@click.pass_obj
def undo_cmd(make_session, group: int | None):
    """Revert GROUP, or the newest change that is still in effect."""
    res = Undo(make_session()).execute(group)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(reverted_text(res.unwrap()))


@cli.command(writes=True)
@click.pass_obj
def redo_cmd(make_session):
    """Revert the newest undo."""
    res = Redo(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(reverted_text(res.unwrap()))


@classification_rules_group.command(name="show", writes=False)
@click.pass_obj
def classification_rules_show_cmd(make_session):
    """Print the classification rules as a rules file."""
    res = ShowRules(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(res.unwrap(), nl=False)


def _action_text(kind: RuleKind, account_name: str, unit_identifier: str | None = None) -> str:
    """The rule's action as the summaries show it: a category rule is just its
    account, so a rule file without transfers prints as it always did."""
    if kind is RuleKind.transfer:
        return f"transfer {account_name}"
    if kind is RuleKind.remittance:
        return f"remittance {account_name} {unit_identifier}"
    return account_name


def _plan_summary(plan: RulePlan) -> str:
    renoted = plan.renoted
    lines = [
        f"{len(plan.added)} added, {len(plan.retired)} retired, {len(plan.reordered)} reordered, "
        f"{len(renoted)} note changed, {plan.unchanged} unchanged"
    ]
    for item in plan.added:
        lines.append(f"  rule {item.rule.position} (new) -> {_action_text(item.rule.kind, item.rule.account, item.rule.unit)} {render_when_inline(item.rule.when)}")
    for rule in plan.retired:
        lines.append(f"  id {rule.rule_id} -> {_action_text(rule.kind, rule.account_name, rule.unit_identifier)} {render_when_inline(rule.when)} (retired)")
    for item in plan.rules:
        if item.kept is not None and item.kept.rule_id in plan.reordered:
            lines.append(f"  id {item.kept.rule_id} -> {_action_text(item.kept.kind, item.kept.account_name, item.kept.unit_identifier)}, now rule {item.rule.position}")
    for item in renoted:
        assert item.kept is not None
        lines.append(f"  id {item.kept.rule_id} -> {_action_text(item.kept.kind, item.kept.account_name, item.kept.unit_identifier)}, note changed")
    return "\n".join(lines)


@classification_rules_group.command(name="load", writes=True)
@click.argument("file", type=click.File("rb"))
@click.option("--yes", is_flag=True, help="Apply without asking.")
@click.pass_obj
def classification_rules_load_cmd(make_session, file, yes: bool):
    """Apply a rules file, showing the plan first."""
    try:
        text = file.read().decode("utf-8")
    except UnicodeDecodeError as err:
        raise click.ClickException(f"{file.name} is not valid UTF-8: {err}") from err
    planned = PlanRuleFile(make_session()).execute(text)
    if planned.is_err:
        raise click.ClickException(str(planned.unwrap_err()))
    plan = planned.unwrap()
    if plan.is_empty:
        click.echo("No changes")
        return
    summary = _plan_summary(plan)
    click.echo(summary)
    if not yes:
        click.confirm("Apply these changes?", abort=True)
    applied = ApplyRuleFile(make_session()).execute(text, plan.base)
    if applied.is_err:
        raise click.ClickException(str(applied.unwrap_err()))
    click.echo(f"Applied: {summary.splitlines()[0]}")


_BANNER_MARKER = "# !! "
_BANNER_HEIGHT = 2


def _with_banner(body: str, err: MalformedRuleFile) -> str:
    message = " ".join(str(err).split())
    return (
        f"{_BANNER_MARKER}kohle: not applied. Fix the problem below and save, or quit without saving to abort.\n"
        f"{_BANNER_MARKER}{message}\n{body}"
    )


def _strip_banner(text: str) -> str:
    lines = text.splitlines(keepends=True)
    while lines and lines[0].startswith(_BANNER_MARKER):
        lines.pop(0)
    return "".join(lines)


def _save_recovery_file(body: str) -> str:
    fd, path = tempfile.mkstemp(prefix="kohle-rules-", suffix=".toml")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(body)
    return path


def _rules_failure(err: Exception, body: str) -> click.ClickException:
    if isinstance(err, RulesChanged):
        return click.ClickException(f"{err}\nyour edits are saved in {_save_recovery_file(body)}")
    return click.ClickException(str(err))


@classification_rules_group.command(name="edit", writes=True)
@click.pass_obj
def classification_rules_edit_cmd(make_session):
    """Edit the classification rules in your editor."""
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not editor:
        raise click.ClickException("no editor: set $VISUAL or $EDITOR, or use `kohle-cli classification-rules show` and `kohle-cli classification-rules load`")
    shown = ShowRules(make_session()).execute()
    if shown.is_err:
        raise click.ClickException(str(shown.unwrap_err()))
    text = shown.unwrap()

    while True:
        edited = click.edit(text, editor=editor, extension=".toml", require_save=True)
        if edited is None:
            click.echo("No changes; nothing applied")
            return
        body = _strip_banner(edited)
        # The placeholder has the banner's height so a TOML syntax error's line
        # number matches the buffer the user sees when the editor reopens.
        planned = PlanRuleFile(make_session()).execute("#\n" * _BANNER_HEIGHT + body)
        if planned.is_ok:
            plan = planned.unwrap()
            break
        err = planned.unwrap_err()
        if not isinstance(err, MalformedRuleFile):
            raise _rules_failure(err, body)
        text = _with_banner(body, err)

    if plan.is_empty:
        click.echo("No changes")
        return
    summary = _plan_summary(plan)
    click.echo(summary)
    click.confirm("Apply these changes?", abort=True)
    applied = ApplyRuleFile(make_session()).execute(body, plan.base)
    if applied.is_err:
        raise _rules_failure(applied.unwrap_err(), body)
    click.echo(f"Applied: {summary.splitlines()[0]}")


@ledger_entries_group.command(name="list-unclassified", writes=False)
@click.pass_obj
def ledger_entries_list_unclassified_cmd(make_session):
    """List the entries no rule has classified."""
    list_unclassified = ListUnclassified(make_session())
    res = list_unclassified.execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    lines = res.unwrap()
    if not lines:
        click.echo("No unclassified lines")
        return
    # entry_id first: it is ledger-entries reclassify's handle onto the line (design §2.4).
    rows = [
        {
            "entry_id": line.entry_id,
            "date": line.entry_date,
            "description": line.description,
            "counterparty": line.counterparty_name or "-",
            "amount": line.amount,
            "account": line.account_name,
        }
        for line in lines
    ]
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f"))


@transfer_group.command(name="list-unmirrored", writes=False)
@click.pass_obj
def transfer_list_unmirrored_cmd(make_session):
    """List the transfers whose mirror has not arrived."""
    res = ListUnmirroredTransfers(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    transfers = res.unwrap()
    if not transfers:
        click.echo("No transfers awaiting a mirror")
        return
    rows = [
        {
            "entry_id": transfer.entry_id,
            "date": transfer.entry_date,
            "description": transfer.description,
            "amount": transfer.amount,
            "account": transfer.account_name,
            "counterpart": transfer.counterpart_name,
        }
        for transfer in transfers
    ]
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f"))


@remittance_group.command(name="list-pending", writes=False)
@click.pass_obj
def remittance_list_pending_cmd(make_session):
    """List the remittances still waiting for their other half."""
    res = ListPendingRemittances(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    remittances = res.unwrap()
    if not remittances:
        click.echo("No pending remittances")
        return
    rows = [
        {
            "entry_id": remittance.entry_id,
            "date": remittance.entry_date,
            "description": remittance.description,
            "direction": remittance.direction.value,
            "amount": remittance.amount,
            "account": remittance.account_name,
            "counterpart": remittance.counterpart_name,
            "unit": remittance.unit_identifier,
        }
        for remittance in remittances
    ]
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f"))


@transfer_group.command(name="join", writes=True)
@click.argument("line_entry", type=int)
@click.argument("transfer_entry", type=int)
@click.pass_obj
def transfer_join_cmd(make_session, line_entry: int, transfer_entry: int):
    """Join a fall-through line to a transfer as its mirror."""
    res = JoinTransfer(make_session()).execute(line_entry, transfer_entry)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Joined entry {line_entry} to transfer {transfer_entry}")


@transfer_group.command(name="unjoin", writes=True)
@click.argument("line_entry", type=int)
@click.pass_obj
def transfer_unjoin_cmd(make_session, line_entry: int):
    """Undo the join of a line to its transfer."""
    res = UnjoinTransfer(make_session()).execute(line_entry)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Unjoined entry {line_entry}")


@remittance_group.command(name="complete", writes=True)
@click.argument("entry_id", type=int)
@click.argument("amount", type=DECIMAL)
@click.pass_obj
def remittance_complete_cmd(make_session, entry_id: int, amount: Decimal):
    """Complete a pending remittance with the currency received (outgoing) or paid out (incoming)."""
    if amount <= 0:
        raise click.BadParameter("must be above 0", param_hint="AMOUNT")
    res = CompleteRemittance(make_session()).execute(entry_id, amount)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    completed = res.unwrap()
    click.echo(f"Completed remittance {entry_id}: {completed.quantity} {completed.unit_identifier} for {completed.euros:.2f} EUR")


@remittance_group.command(name="uncomplete", writes=True)
@click.argument("entry_id", type=int)
@click.pass_obj
def remittance_uncomplete_cmd(make_session, entry_id: int):
    """Reverse a remittance's completion, returning it to pending so it can be completed again."""
    res = UncompleteRemittance(make_session()).execute(entry_id)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Remittance {entry_id} is pending again")


def _move_kind_text(move: RerunMove) -> str:
    match move.kind:
        case ClassificationKind.mirror:
            return f"mirror of {move.mirror_of}"
        case ClassificationKind.remittance:
            return f"remittance {move.account_name} {move.unit_identifier}"
        case _:
            return move.kind.value


@classification_rules_group.command(name="run", writes=True)
@click.option("--yes", is_flag=True, help="Apply without asking.")
@click.pass_obj
def classification_rules_run_cmd(make_session, yes: bool):
    """Classify unclassified entries with the current rules."""
    planned = PlanClassifyRules(make_session()).execute()
    if planned.is_err:
        raise click.ClickException(str(planned.unwrap_err()))
    moves = planned.unwrap()
    if not moves:
        click.echo("No unclassified line matches a rule")
        return
    rows = [
        {
            "entry_id": move.entry_id,
            "date": move.entry_date,
            "description": move.description,
            "amount": move.amount,
            "from": move.bucket_name,
            "to": PENDING_REMITTANCES if move.kind is ClassificationKind.remittance else move.account_name,
            "rule": "-" if move.rule_id is None else move.rule_id,
        }
        for move in moves
    ]
    # Absent for category-only plans, so their output is as it always was.
    if any(move.kind is not ClassificationKind.category for move in moves):
        for row, move in zip(rows, moves, strict=True):
            row["kind"] = _move_kind_text(move)
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f"))
    if not yes:
        click.confirm(f"Move {len(moves)} line(s)?", abort=True)
    applied = ApplyClassifyRules(make_session()).execute(moves)
    if applied.is_err:
        raise click.ClickException(str(applied.unwrap_err()))
    click.echo(f"Moved {len(moves)} line(s)")


@ledger_entries_group.command(name="reclassify", writes=True)
@click.argument("entry_id", type=int)
@click.argument("account")
@click.pass_obj
def ledger_entries_reclassify_cmd(make_session, entry_id: int, account: str):
    """Move an entry to another account."""
    reclassify = Reclassify(make_session())
    res = reclassify.execute(entry_id, account)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Reclassified entry {entry_id} to {account}")


@split_group_group.command(name="add", writes=True)
@click.argument("name")
@click.pass_obj
def split_group_add_cmd(make_session, name: str):
    """Add a split group, such as a trip."""
    add_group = AddSplitGroup(make_session())
    res = add_group.execute(name)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Added split group {name} with id {res.unwrap().id}")


@split_group_group.command(name="rename", writes=True)
@click.argument("old")
@click.argument("new")
@click.pass_obj
def split_group_rename_cmd(make_session, old: str, new: str):
    """Rename a split group."""
    group_id = _looked_up(FindSplitGroupId(make_session()).execute(old))
    res = RenameSplitGroup(make_session()).execute(group_id, new)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    edited = res.unwrap()
    if not edited.changed:
        click.echo(f"Group {edited.after} already has that name; nothing changed")
        return
    click.echo(f"Renamed group {edited.before} to {edited.after}")


@ledger_entries_group.command(name="split", writes=True)
@click.argument("entry_id", type=int)
@click.option("--mine", "own_share", type=DECIMAL, required=True, help="Your own share of the line")
@click.option(
    "--share",
    "shares",
    multiple=True,
    required=True,
    callback=_parse_shares,
    help="PERSON:QUANTITY, repeatable, one per person account",
)
@click.option(
    "--group", "group_name", default=None,
    help="Trip/label to tag the split under; absent clears it, present sets or moves it",
)
@click.pass_obj
def ledger_entries_split_cmd(
    make_session, entry_id: int, own_share: Decimal, shares: list[PersonShare], group_name: str | None
):
    """Split an imported entry between you and other people."""
    split = SplitImportedEntry(make_session())
    res = split.execute(entry_id, own_share, shares, group_name)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Split entry {entry_id}: {own_share} own, " + ", ".join(f"{s.person_name} {s.quantity}" for s in shares))


@ledger_entries_group.command(name="unsplit", writes=True)
@click.argument("entry_id", type=int)
@click.pass_obj
def ledger_entries_unsplit_cmd(make_session, entry_id: int):
    """Undo the split of an entry."""
    unsplit = UnsplitEntry(make_session())
    res = unsplit.execute(entry_id)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    click.echo(f"Undid the split of entry {entry_id}")


@report_group.command(name="owed", writes=False)
@click.option("--by-group", is_flag=True, default=False, help="Break the view down per group instead")
@click.pass_obj
def report_owed_cmd(make_session, by_group: bool):
    """Show what each person owes you or you owe them."""
    if by_group:
        _print_who_owes_what_by_group(make_session)
        return

    res = WhoOwesWhat(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    people = res.unwrap()
    if not people:
        click.echo("No person accounts")
        return
    # A person with no balances at all (never split against) renders "-",
    # distinct from a settled person's UnitBalance(quantity=0) rendering
    # "0.00" — the distinction issue 022's last criterion asks for (design
    # §7.1).
    rows = [
        row
        for person in people
        for row in (
            [{"person": person.person_name, "unit": "-", "balance": "-"}]
            if not person.balances
            else [
                {"person": person.person_name, "unit": b.unit_identifier, "balance": f"{b.quantity:.2f}"}
                for b in person.balances
            ]
        )
    ]
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f"))


def _print_who_owes_what_by_group(make_session):
    res = WhoOwesWhatByGroup(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    groups = res.unwrap()
    if not groups:
        click.echo("No split groups")
        return
    for group in groups:
        click.echo(f"\n{group.group_name}")
        if not group.allocations:
            click.echo("  No splits in this group")
            continue
        rows = [
            {"person": person.person_name, "unit": b.unit_identifier, "from splits": b.quantity}
            for person in group.allocations
            for b in person.balances
        ]
        click.echo(tabulate(rows, headers="keys", floatfmt=".2f"))
    # These figures are a historical allocation, not a live balance: they
    # do not fall as debts get settled, unlike `kohle-cli report owed`'s own totals
    # (design §2.3, §7.2).
    click.echo("\nNote: group figures are historical allocations, not settlement-adjusted balances.")


def _market_columns(row: ValuedRow) -> dict[str, object]:
    price: Decimal | None = None
    price_date: date | None = None
    match row.close:
        case Fresh(c) | Stale(c):
            price, price_date = c.price, c.price_date
    return {
        "price": price,
        "price date": price_date,
        "market value": row.market_value,
        "status": market_status(row),
    }


def _market_table(rows: list[dict], sources: Sequence[ValuedRow | None]) -> str:
    """Tabulate rows whose `price` came from `sources` (None for rows that have
    no valued source). When some close is quoted outside euros, a `quoted in`
    column labels each price, and a currency's own price is shown to 8 places
    because a rate such as 0.0104 would otherwise print as 0.01. Otherwise the
    table is exactly the plain one."""
    quotes: list[str | None] = [
        s.close.close.currency if s is not None and isinstance(s.close, Fresh | Stale) else None
        for s in sources
    ]
    if all(q in (None, BASE_CURRENCY) for q in quotes):
        return tabulate(rows, headers="keys", floatfmt=".2f", missingval="-")
    shown: list[dict] = []
    for row, source, quote in zip(rows, sources, quotes, strict=True):
        new: dict = {}
        for key, value in row.items():
            if key == "price" and value is not None:
                places = 8 if source is not None and row_kind(source) is UnitKind.currency else 2
                new[key] = f"{value:.{places}f}"
                new["quoted in"] = quote
            else:
                new[key] = value
                if key == "price":
                    new["quoted in"] = None
        shown.append(new)
    width = max(len(r["price"]) for r in shown if r["price"] is not None)
    for r in shown:
        if r["price"] is not None:
            r["price"] = r["price"].rjust(width)
    price_column = list(shown[0]).index("price")
    return tabulate(shown, headers="keys", floatfmt=".2f", missingval="-", disable_numparse=[price_column])


def _echo_subtotals(subtotals: list[Subtotal]) -> None:
    if not subtotals:
        return
    rows = [{"currency": s.currency, "market value": s.native, "in EUR": s.euro} for s in subtotals]
    click.echo("\n" + tabulate(rows, headers="keys", floatfmt=".2f", missingval="-"))


def _percent_suffix(percent: Decimal | None) -> str:
    return "" if percent is None else f" ({percent:.2f}%)"


def _unit_names(make_session) -> dict[str, str]:
    res = ListUnits(make_session()).execute()
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    return {u.identifier: u.name for u in res.unwrap()}


def _net_worth_rows(section: str, rows: list[ValuedBalance], names: dict[str, str]) -> list[dict]:
    return [
        {
            "section": section,
            "unit": r.balance.unit_identifier,
            "name": names[r.balance.unit_identifier],
            "quantity": r.balance.quantity,
            **_market_columns(r),
            "at cost": r.balance.at_cost,
        }
        for r in rows
    ]


@report_group.command(name="net-worth", writes=False)
@MAX_AGE_DAYS
@click.pass_obj
def report_net_worth_cmd(make_session, max_age_days: int):
    """Show net worth valued in the base unit."""
    res = ValuedNetWorth(make_session()).execute(date.today(), max_age_days)  # noqa: DTZ011 - the user's local date, by design
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    report = res.unwrap()
    names = _unit_names(make_session)
    own = sorted(report.own, key=lambda r: names[r.balance.unit_identifier].casefold())
    receivables = sorted(report.receivables, key=lambda r: names[r.balance.unit_identifier].casefold())
    rows = _net_worth_rows(OWN_ACCOUNTS, own, names) + _net_worth_rows(RECEIVABLES, receivables, names)
    click.echo(_market_table(rows, [*own, *receivables]))
    # The total folds receivables in rather than reporting them separately
    # (design §2.4) — the breakdown above is what makes that checkable
    # rather than a bare number the user has to trust.
    click.echo(f"\nNet worth (at cost): {report.at_cost.net_worth_at_cost:.2f}")
    click.echo(f"Net worth (at market): {report.net_worth_at_market:.2f}")
    click.echo(estimates_line(report.estimates))
    _echo_subtotals(report.subtotals)


@report_group.command(name="open-positions", writes=False)
@MAX_AGE_DAYS
@click.pass_obj
def report_open_positions_cmd(make_session, max_age_days: int):
    """Show open positions with their cost and market value."""
    res = QueryPositions(make_session()).execute(date.today(), max_age_days)  # noqa: DTZ011 - the user's local date, by design
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    positions = res.unwrap().positions
    if not positions:
        click.echo("No positions")
    else:
        names = _unit_names(make_session)
        positions = sorted(positions, key=lambda p: names[p.holding.unit_identifier].casefold())
        rows = [
            {
                "unit": p.holding.unit_identifier,
                "name": names[p.holding.unit_identifier],
                "quantity": p.holding.quantity,
                **_market_columns(p),
                "FIFO cost": p.holding.fifo_cost,
                "unrealised gain": p.unrealised_gain,
                "gain %": gain_percent(p.unrealised_gain, p.holding.fifo_cost),
            }
            for p in positions
        ]
        click.echo(_market_table(rows, positions))
    click.echo(f"\nMarket value: {at_market(positions):.2f}")
    click.echo(f"FIFO cost: {fifo_cost(positions):.2f}")
    total_gain = unrealised_gain(positions)
    click.echo(f"Unrealised gain: {total_gain:.2f}{_percent_suffix(gain_percent(total_gain, fifo_cost(positions)))}")
    click.echo(estimates_line(summarise(positions)))
    _echo_subtotals(res.unwrap().subtotals)


@report_group.command(name="realised-gains", writes=False)
@click.option(
    "--year", type=click.IntRange(min=1), default=None,
    help="Only sales dated in this year; their cost still comes from earlier lots",
)
@click.pass_obj
def report_realised_gains_cmd(make_session, year: int | None):
    """Show realised gains and losses on sales."""
    res = QueryRealised(make_session()).execute(year)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    sales = res.unwrap()
    if not sales:
        click.echo("No sales")
    else:
        names = _unit_names(make_session)
        rows = [
            {
                "date": s.entry_date,
                "account": s.account_name,
                "unit": s.unit_identifier,
                "name": names[s.unit_identifier],
                "quantity": s.quantity,
                "proceeds": s.proceeds,
                "FIFO cost": s.fifo_cost,
                "gain": s.gain,
                "gain %": gain_percent(s.gain, s.fifo_cost),
            }
            for s in sales
        ]
        click.echo(tabulate(rows, headers="keys", floatfmt=".2f", missingval="-"))
    total_gain = realised_gain(sales)
    total_cost = sum((s.fifo_cost for s in sales), Decimal(0))
    click.echo(f"\nRealised gain: {total_gain:.2f}{_percent_suffix(gain_percent(total_gain, total_cost))}")


@report_group.command(name="settle-up", writes=False)
@click.option(
    "--group", "group_name", default=None,
    help="Restrict to one group's participants, keeping their full balances (design §8.2)",
)
@click.pass_obj
def report_settle_up_cmd(make_session, group_name: str | None):
    """Show the payments that settle up what people owe."""
    res = SettleUp(make_session()).execute(group_name)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    transfers = res.unwrap()
    if not transfers:
        click.echo("No transfers needed")
        return

    rows = [
        {
            "payer": transfer.payer or "you",
            "payee": transfer.payee or "you",
            "unit": transfer.unit_identifier,
            "quantity": transfer.quantity,
        }
        for transfer in transfers
    ]
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f"))

    # The command has no way to know which cash account either side of a
    # transfer touching "you" should use, and a "default cash account"
    # setting would be a configuration mechanism this codebase does not
    # have — the user supplies their own account and fills in the date and
    # description (design §8.3).
    for transfer in transfers:
        payer = transfer.payer or "<your account>"
        payee = transfer.payee or "<your account>"
        click.echo(
            f'Settle with: kohle-cli record <date> "<description>" {transfer.quantity:.2f} '
            f"--from {payer} --to {payee}"
        )


@price_group.command(name="set-source", writes=True)
@click.argument("unit")
@click.argument("plugin")
@click.argument("symbol")
@click.option(
    "--currency", "quote_currency", default=BASE_CURRENCY, show_default=True,
    help="Currency the symbol's closes are quoted in: EUR or an existing currency unit",
)
@click.pass_obj
def price_set_source_cmd(make_session, unit: str, plugin: str, symbol: str, quote_currency: str):
    """Choose the price plugin, symbol and quote currency for a unit."""
    res = SetPriceSource(make_session()).execute(
        unit, plugin, symbol, sorted(load_price_plugins()), quote_currency
    )
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    binding = res.unwrap()
    click.echo(f"Price source for {unit}: {binding.plugin_name} {binding.symbol}")


def _currency_suffix(currency: str) -> str:
    return "" if currency == BASE_CURRENCY else f" {currency}"


def _fetch_row(outcome: FetchOutcome) -> dict[str, str]:
    match outcome:
        case Priced():
            previous = outcome.previous
            # The stored price carries the column's padding (12.50000000);
            # the close above it comes from the plugin and does not.
            detail = (
                f"previous {previous.price.normalize():f}{_currency_suffix(previous.currency)} on {previous.price_date}"
                if previous
                else "previous none"
            )
            return {
                "unit": outcome.unit.identifier,
                "source": f"{outcome.plugin_name}:{outcome.symbol}",
                "outcome": "priced",
                "date": str(outcome.close.price_date),
                "close": f"{outcome.close.price}{_currency_suffix(outcome.close.currency)}",
                "detail": detail,
            }
        case AlreadyStored():
            return {
                "unit": outcome.unit.identifier,
                "source": f"{outcome.plugin_name}:{outcome.symbol}",
                "outcome": "already stored",
                "date": str(outcome.price_date),
                "close": "-",
                "detail": "-",
            }
        case Unpriced():
            return {
                "unit": outcome.unit.identifier,
                "source": f"{outcome.plugin_name}:{outcome.symbol}",
                "outcome": "unpriced",
                "date": "-",
                "close": "-",
                "detail": str(outcome.reason),
            }
        case Unbound():
            return {
                "unit": outcome.unit.identifier,
                "source": "-",
                "outcome": "unbound",
                "date": "-",
                "close": "-",
                "detail": "-",
            }
        case _:
            assert_never(outcome)


@price_group.command(name="fetch", writes=True)
@click.pass_obj
def price_fetch_cmd(make_session):
    """Fetch prices from the configured price sources."""
    targets_res = ListPriceTargets(make_session()).execute()
    if targets_res.is_err:
        raise click.ClickException(str(targets_res.unwrap_err()))
    targets = targets_res.unwrap()
    if not targets.by_plugin and not targets.unbound:
        click.echo("No held securities")
        return

    plugins = load_price_plugins() if targets.by_plugin else {}
    fetched = call_price_plugins(targets, plugins)
    report_res = AppendPrices(make_session()).execute(targets, fetched, date.today())  # noqa: DTZ011 - the user's local date, by design
    if report_res.is_err:
        raise click.ClickException(str(report_res.unwrap_err()))
    report = report_res.unwrap()
    outcomes = report.outcomes

    click.echo(tabulate([_fetch_row(outcome) for outcome in outcomes], headers="keys"))
    for unrequested in report.ignored:
        click.echo(str(unrequested))
    unpriced = sum(isinstance(outcome, Unpriced) for outcome in outcomes)
    if unpriced:
        raise click.ClickException(f"{unpriced} held securities unpriced")


@report_group.command(name="net-worth-history", writes=False)
@click.option(
    "--from", "start", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="First date sampled; defaults to the earliest ledger entry",
)
@click.option(
    "--to", "end", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="Last date sampled, not after today; defaults to today",
)
@click.option(
    "--role", type=click.Choice([r.value for r in Role]), default=None,
    help="Only rows sampled for this role; the row dated --to is always shown",
)
@MAX_AGE_DAYS
@click.pass_obj
def report_net_worth_history_cmd(make_session, start, end, role: str | None, max_age_days: int):
    """Show net worth sampled over time."""
    today = date.today()  # noqa: DTZ011 - the user's local date, by design
    window = history_range(start.date() if start else None, end.date() if end else None, today)
    if window.is_err:
        err = window.unwrap_err()
        raise click.BadParameter(err.problem, param_hint=f"--{err.field}")
    start_date, end_date = window.unwrap()
    res = NetWorthHistory(make_session()).execute(
        start_date,
        end_date,
        max_age_days,
        Role(role) if role is not None else None,
        calendars=load_calendar_plugins(),
    )
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    report = res.unwrap()
    rows = [
        {
            "date": r.on,
            "at cost": r.report.at_cost.net_worth_at_cost,
            "at market": r.report.net_worth_at_market,
            "estimated": f"{r.report.estimates.estimated} of {r.report.estimates.holdings}",
            "role": ", ".join(role.value for role in r.roles) or None,
        }
        for r in report.rows
    ]
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f", missingval="-"))
    if report.payday_missing:
        click.echo(
            "No salary rows: no payday is recorded from the start; "
            'add one with `kohle-cli payday set --from start "<rule>"`'
        )


@report_group.command(name="budget", writes=False)
@click.option(
    "--from", "start", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="Show periods overlapping from this date; defaults to 1 January of --to's year",
)
@click.option(
    "--to", "end", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="Show periods overlapping up to this date, not after today; defaults to today",
)
@click.pass_obj
def report_budget_cmd(make_session, start, end):
    """Show spending against caps for each period."""
    today = date.today()  # noqa: DTZ011 - the user's local date, by design
    window = budget_range(start.date() if start else None, end.date() if end else None, today)
    if window.is_err:
        err = window.unwrap_err()
        raise click.BadParameter(err.problem, param_hint=f"--{err.field}")
    start_date, end_date = window.unwrap()
    res = QueryBudget(make_session()).execute(start_date, end_date, today, calendars=load_calendar_plugins())
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    report = res.unwrap()
    rows = [
        {
            "account": r.account,
            "from": r.period.start,
            "to": r.period.end,
            "cap": r.period.cap,
            "spent": r.spent,
            "over/under": r.over,
            "note": ", ".join(
                filter(None, (budget_note(r), r.period.overdue_since and f"salary overdue since {r.period.overdue_since}"))
            ) or None,
        }
        for r in report.rows
    ]
    for label, spent in (("Unclassified Expense", report.unclassified), ("(uncapped)", report.uncapped)):
        rows.append({
            "account": label, "from": start_date, "to": end_date, "cap": None,
            "spent": spent, "over/under": None, "note": None,
        })
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f", missingval="-"))


@report_group.command(name="spending", writes=False)
@click.option(
    "--from", "start", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="First day; defaults to 29 days before --to, a range of 30 days",
)
@click.option(
    "--to", "end", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
    help="Last day, not after today; defaults to today",
)
@click.pass_obj
def report_spending_cmd(make_session, start, end):
    """Show net spending per expense category, with each category's sub-accounts."""
    today = date.today()  # noqa: DTZ011 - the user's local date, by design
    window = spending_range(start.date() if start else None, end.date() if end else None, today)
    if window.is_err:
        err = window.unwrap_err()
        raise click.BadParameter(err.problem, param_hint=f"--{err.field}")
    start_date, end_date = window.unwrap()
    res = QuerySpending(make_session()).execute(start_date, end_date)
    if res.is_err:
        raise click.ClickException(str(res.unwrap_err()))
    spending = res.unwrap()
    if not spending:
        click.echo(NO_SPENDING)
        return
    rows = [
        {"account": _tree_label(r.name, r.depth, r.has_children), "spent": r.spent, "share": share_text(r.share)}
        for r in spending
    ]
    click.echo(tabulate(rows, headers="keys", floatfmt=".2f", missingval="-"))
    total = sum((r.spent for r in spending if r.depth == 0), Decimal(0))
    click.echo(net_spending_text(total, start_date, end_date))


if __name__ == "__main__":
    cli()
