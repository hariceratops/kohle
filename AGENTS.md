# Project: kohle

## Context

Kohle is a personal money manager for the command line, written in Python
3.12 and installed as a `uv` project. It keeps a double-entry ledger in
SQLite through SQLAlchemy 2.0, with Alembic managing the schema. Statements
(bank cash movements and broker trades) arrive through importer plugins
discovered from the `kohle.plugins` entry-point group, which return typed
`CashRow` / `SecurityRow` values; rows are deduplicated by their native
reference, scoped to the cash account. `kohle-cli` is the primary frontend;
`kohle-tui` is a Textual application over the same use cases: it browses
accounts, statements, net worth and the budget, charts the budget, spending
and net worth over time (bars and braille lines, each behind a `v` toggle or
on a view of its own), imports statements, edits
account names, IBANs and parents and entry descriptions, and undoes and
redoes. Each user action is one use-case call through `KohleApp.read` or
`KohleApp.write`, which refuses writes on a reader device. Code both
frontends share (value parsing, the import orchestration, the wording they
print) lives in `kohle/app/`.

The ledger lives at `KOHLE_DB`, else `ledger.path` in `config.toml`, else
`$XDG_DATA_HOME/kohle/kohle.db`; its schema
is created and upgraded only by `kohle-cli init` and `migrate`, from the
Alembic migrations packaged in `kohle/db/migrations/`, and every other command
checks its revision first. Ledger-wide settings live in the `settings` table,
keyed by the registry in `kohle/use_cases/settings.py` (empty today), never in
environment variables. The workday calendar is not a setting: it is an
effective-dated history of ISO codes in `calendar_entries`; the country part of
the code in force picks a calendar plugin, a third kind in `kohle.plugins`,
which the app layer loads and hands to use cases.
`kohle/use_cases/recurrence.py` asks only `Calendar.is_closed`. Payday is an
effective-dated rule in `payday_entries` that may name a salary account: within an entry's
span every date on which that account's subtree nets to a credit is an observed payday, the
rule fills in before the first credit and forecasts after the last, and
`kohle/use_cases/payday.py` derives them on every read and stores nothing. The net-worth
`salary` sample follows it, and
the sampling list holds `mid-month` rules only. Spending caps are an
effective-dated history per expense account in `cap_entries`; and the
net-worth-history sampling rules are a stored list in `sampling_rule_lists`. Device settings live in `$XDG_CONFIG_HOME/kohle/config.toml`, keyed
by the separate registry in `kohle/infrastructure/device_config.py`; kohle
never writes that file.

The ledger is multi-unit: every journal line carries a quantity, the unit it
is denominated in, and the price that unit had at the time of the
transaction. Cash in the base currency is stored at price 1, so cash lines
and asset lines have the same shape and reporting never branches on which
kind it is. Prices fetched later live in their own table and are read only by
reporting, never by transaction recording — a recorded entry must not depend
on what a price source said on any particular day. `kohle-cli price fetch` is the only
writer of that table. It calls price plugins, a second plugin kind in the same
entry-point group as the importers, each unit bound to exactly one plugin and
symbol by `kohle-cli price set-source`. `kohle-cli report balance` and `kohle-cli report net-worth` value holdings at the
latest stored close, marking stale and missing prices, through
`kohle/use_cases/reporting.py`; that module is separate because a test forbids
`journal.py` from touching prices, and `prices.py` holds the writers. `kohle-cli report budget` and `kohle-cli report spending` read no prices; they live in
`kohle/use_cases/budgeting.py` and `kohle/use_cases/spending.py`, which the price guard covers like `journal.py`.

Accounts form a tree and everything is an account: bank accounts, virtual
sub-accounts for earmarked savings, instruments, expense categories, and
people (their own `People` branch, holding what they owe or are owed). A
parent account's balance is the sum of its children, so only leaf accounts
may be posted to. Account names are globally unique because lookup is by
bare name; scoping a name to its parent needs qualified paths, which do not
exist yet.

Code is layered `app` → `use_cases` → `services` → `infrastructure` /
`domain`. Use cases validate and compose; services own persistence and are
the only layer that touches a `Session`. A use case runs inside a
`UnitOfWork` that wraps one database transaction and records an audit trail
of `Operation` rows through the `crud_create` decorator. The `OperationGroup`
holding them is created on the first recorded write, so a use case that only
reads leaves no trace and group ids run consecutively across writes.
Functions return
`Result[T, E]` rather than raising; domain errors are `Exception` subclasses
used as error values and are not thrown.

Every runtime write goes through the `crud_*` decorators, which record
one `Operation` per created, deleted or restored row and per changed
column (before-value in `state`, after-value in `after_state`). Undo
reverts one `OperationGroup` atomically and is itself a group, linked
by `undoes_group_id`. Nothing is physically deleted: rows carry
`deleted_at`, every read inside `ctx.run` sees live rows only, and
every unique key is a partial index over live rows.

Classification rules store their condition tree as canonical TOML text
(`rules.condition`) beside an `account_id` foreign key, and the
`kohle/use_cases/conditions.py` module parses, renders and compiles it. The
condition and the account are immutable: a change retires the rule and adds a
new one, and only the priority and note are ever updated. `match_rule` is pure
and session-free, so the import loop opens no second transaction. A
`kohle-cli classification-rules run` move is recorded in `classifications.rerun_rule_id`, never as
a correction.

Fields are edited in place by one use case per field, keyed by id
(`execute(id, value)`, returning `Edited`): an account's name, IBAN and
parent, a unit's display name, a split group's name, and the description of an
entry that was not imported. Each call is one labelled group, and an edit to
the current value writes nothing. The tree and IBAN rules (leaf postings, leaf
rule targets, childless buckets, no cycles, IBANs unique once normalised) are
defined once in `kohle/use_cases/accounts.py` and checked by the commands that
place accounts and by every undo and redo.

## Documentation

`docs/` is the user-facing description of behaviour; the README is only a
pitch that points to it. Build it with `uv run --with-requirements
docs/requirements.txt mkdocs build --strict -f docs/mkdocs.yml`; the notes for
people working on kohle live in `dev/docs/`, built the same way with
`-f dev/docs/mkdocs.yml`. The `console` blocks in the pages are run by
`tests/docs_examples.py` against a scratch ledger, and its module docstring
defines the syntax.

A new `kohle-cli` command follows the naming convention in
`dev/docs/command-names.md`: it joins a concept group, and only the nine
everyday verbs are top-level. Tests enforce the top level and that every
quoted `kohle-cli <path>` resolves.

A slice that changes user-visible behaviour updates the matching guide page in
the same PR. A checked example whose output changes fails the suite until the
page follows, so fix the page rather than loosening the example. The README
roadmap follows the briefs in `dev/inbox/`. Personal data or preferences, from
the briefs or from the author's own ledger and setup, never appear in
user-facing docs; examples use fictional accounts, people and amounts.

## Overrides

Broad exception catching at transaction boundaries: `DbTransactionContext.run`
and `DbTransaction.execute` catch `Exception` rather than an explicit list of
types. This replaces the general rule that exceptions should be caught by
explicit type. The justification is that these two functions are the seam
where the codebase converts arbitrary failure into a `Result` and rolls the
transaction back — an unanticipated exception escaping there would commit or
leak a half-written ledger entry, which is the one outcome the design exists
to prevent. Ruff reports these as `BLE001`; they are deliberate. Anywhere
else, catch explicit types.
