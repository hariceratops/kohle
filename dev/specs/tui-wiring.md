# TUI wiring

## Overview

`kohle-tui` is meant to be the second frontend over the same use cases the
CLI calls. The intended way to use kohle interactively is to run it on the Pi
over SSH (`device-topology-and-sync`). Today it is two disconnected halves.
The shipped entry point (`kohle/app/tui/tui.py`) shows a static welcome and
reaches no use case. The table editor exists only as a `DemoApp` in
`table_editor.py`, and that file imports `DebitCategory` and a
`debit_categories` module, neither of which exists any more since the ledger
rework. Nothing under `kohle/app/tui/` runs. This feature makes the TUI a
working frontend in three ordered parts:

1. **Read-only:** browse accounts, account statements, net worth and the
   budget.
2. **Simple read-write:** import a statement.
3. **Complex read-write:** undo, redo and cell edits, with the full error
   handling that edits need.

Each part is useful on its own and lands before the next one starts.

This document replaces the brief of the same name. `git log` still holds the
brief.

## Decisions (made by the user, 2026-12-06)

- **Three parts, in this order: read-only, then simple read-write, then
  complex read-write.** The read side of the generic table layer lands before
  any edit machinery. This replaces an earlier proposal in this interview,
  which put account, unit and split-group tables with adds and edits first.
- **What a use case is from a frontend.** The TUI calls the same use-case
  classes the same way the CLI does: `UseCase(make_session()).execute(...)`,
  once per user action.
  - The frontend holds only the session factory.
  - One user action is one transaction, and a write is one group, so one
    undo step.
  - No session or transaction outlives one call.
  - The table controller never opens a `UnitOfWork` itself.
- **Errors never end the TUI.** A `Result` error is shown to the user with the
  use case's own message. Unexpected exceptions are already turned into
  `Result` errors by `DbTransaction`, so they are shown the same way. This
  holds from part 1 on. Part 3 adds the behaviour specific to edits.
- **The table layer stays generic, rebuilt over row dataclasses.**
  - Its rows are flat frozen dataclasses returned by use cases, never ORM
    instances, and its columns come from the dataclass fields.
  - Edits are declared in the app layer and bound to use-case classes.
  - Text-to-value parsing lives in one app-layer module shared by the CLI and
    the TUI. It is separate from the lossless trail codec in
    `kohle/infrastructure/value_codec.py`.
  - Accounts are shown as a tree.
  - An account's parent is set through a fuzzy picker over account names.
- **Dead code is deleted first:**
  - the serde machinery in `kohle/infrastructure/model_serde.py`, together
    with its two known `Serializer` defects;
  - `__get_policy__` in `kohle/domain/models.py`, which has no callers;
  - `DemoApp`, and everything that refers to `DebitCategory` or
    `debit_categories`;
  - the duplicate `AppPalleteCommands`.
- **Navigation.** A small fixed set of screens, reached by key bindings and
  shown in the footer. The command palette offers the same screens and
  actions as a shortcut. It is not the only way in.
- **Reporting views are in scope, read-only.** An earlier answer in this
  interview accepted "reporting stays CLI-only". The user's scope statement
  puts net worth and the budget cap summary in the TUI as read-only views,
  and that statement wins. Correct this before freezing if it is wrong.
- **Rules and budget definitions stay file- and CLI-edited.** This covers
  classification rules, caps and recurrence rules. The TUI shows the budget
  report but does not edit what produces it.
- **Delete is not a TUI action.** The `ctrl+d` binding goes. A row is removed
  by undoing the group that created it.
- **Undo and redo** work as the CLI's do: they act on the newest group in the
  whole ledger, not only on the TUI's own writes. They ask for no
  confirmation, because redo exists.
- **Reader devices** can browse. Every write (import, edit, undo, redo) is
  refused with the `DeviceIsReader` message before any use case runs, as in
  the CLI.
- **Freshness.** The visible data reloads on every screen switch, after every
  write, and on a refresh key. The TUI does not watch for changes.
- **Docs.** One short TUI guide page with fictional data and no checked
  `console` examples.

## Screens (user, 2026-12-06)

Layout decisions made with the user. The architect still owns widget choice.

- **Shell:** a header with the ledger path and a `READER` badge on a reader
  device. A tab bar switches screens: Accounts, Statement, Net worth,
  Budget, Import, History. A one-line status bar shows the last error or
  message. The footer shows the current screen's keys.
- **Keys are vim-style throughout**, always: `j`/`k` move, `h`/`l` collapse
  and expand or switch tab, `gg`/`G` jump, `/` filters or searches, `:` opens
  the command palette, `escape` goes back. Arrow keys work too. Mutating keys
  arrive with their parts: `u` undo, `ctrl+r` redo, `e` edit a cell.
- **Accounts:** a tree with columns account, type, IBAN. `enter` opens the
  account's statement.
- **Statement:** one account over one period, rows of date, description,
  quantity and unit. No running balance, since the CLI has none. The range is
  typed as a from date and a to date. `[` and `]` shift the range back and
  forward by its own length. It does not snap to budget or payday periods. A
  calendar picker is built only if two typed date fields prove unfriendly.
- **Net worth:** a summary strip on top with the total, as-of date, and the
  count of estimated and stale holdings, then a table of holdings with a flag
  column, then per-currency subtotals.
- **Budget:** a summary strip on top with total spent against total capped
  for the range, then one row per cap period in the range, each with its own
  period start and end, cap, spent, over and note (over, short, partial day),
  then the unclassified and uncapped rows. Overshoot is red. The range is a
  typed from and to date with the CLI's defaults (1 January through today).
  Periods come from each cap's own recurrence, so no calendar-month
  assumption is made, and no stepping applies.
- **Import:** a form with plugin, cash account, instrument account (broker
  plugins only), and a typed file path. A file tree is built only if the
  typed path proves a nuisance.
- **History:** a table of groups with time, label and whether it can be
  undone. `u` undoes the selected group.
- **Colour:** a minimal palette: red for overshoot and errors, amber for
  stale or estimated values. Theming and styling wait for the January
  release.

## Requirements

### Throughout

- `kohle-tui` starts the same way `kohle-cli` does: it reads `config.toml`,
  resolves the ledger and checks its schema revision. If any of these fails,
  it exits with the same message the CLI would print, before any screen is
  shown.
- **Errors:**
  - No `Result` error, expected or not, exits the TUI or leaves a traceback
    on screen.
  - The message shown is the error's own text, the same as the CLI prints for
    the same failure.
  - A `LedgerBusy` error is shown like any other error.
- **Reader devices:**
  - Every read works.
  - Every write action is refused with the `DeviceIsReader` message, and no
    use case runs.
- **Freshness:**
  - A screen reloads its data when it is shown and after any write made from
    the TUI.
  - A refresh key reloads the current screen on demand. This picks up writes
    from the CLI or from cron, such as `fetch-prices` on the Pi.
- **Navigation:**
  - Every screen is reachable by a key binding listed in the footer, and
    through the command palette.
  - `escape` goes back.

### Part 1: read-only

- **Accounts:**
  - The account tree, with each account's type and IBAN.
  - From an account, its statement opens.
- **Account statement:**
  - The lines posted to one account over a period, one row per line.
  - Each row shows the entry's date and description, and the line's quantity
    and unit.
  - The date range can be changed.
- **Net worth:** a point-in-time snapshot as of today, with no period control.
  The same figures as `kohle-cli net-worth`, valued at the
  latest stored close. It marks stale and missing prices, and shows
  estimated holdings and per-currency subtotals.
- **Budget:** the same report as `kohle-cli budget`, showing spending against
  caps for each cap period in a from/to range, plus the unclassified and
  uncapped rows. The default range is the CLI's default.
- **No writes.** Opening, browsing or refreshing any of these leaves the
  audit trail unchanged.

### Part 2: simple read-write

- **Import a statement.** The user picks:
  - an installed importer plugin;
  - the cash account;
  - for broker plugins, the instrument account;
  - a statement file on the machine the TUI runs on.

  The TUI then runs the same plugin call and `ImportStatement` as
  `kohle-cli import-statement`.
- On success it reports the number of entries imported, as the CLI does. The
  import is one group, so one undo step once part 3 lands.
- **Failures are shown, and nothing is written.** This covers:
  - a plugin error;
  - a file that cannot be read;
  - an unknown account;
  - a statement that fails validation;
  - a failure partway through the import.

  The ledger is left exactly as it was, which `ImportStatement` already
  guarantees.
- Export is not possible today and is not part of this feature.

### Part 3: complex read-write

- **Undo and redo:**
  - Global keys for undo and redo, the same as CLI `undo` and `redo`.
  - After either one, the TUI shows the reverted group's label and reloads
    the current screen.
  - A refused undo or redo shows the refusal's message, naming the blocking
    groups, and writes nothing.
- **History screen:**
  - Lists the groups from `ListOperations`, with label, time and undo links.
  - Marks the groups that cannot be undone.
  - Undoes the selected group.
- **Cell edits**, each bound to an existing `edit-and-update` use case,
  `execute(id, value)`:
  - in the accounts view: name (`RenameAccount`), IBAN (`SetAccountIban`,
    with an explicit way to clear it), and parent (`MoveAccount`, chosen
    through the fuzzy picker, with an explicit choice for the top level);
  - in the statement view: the entry's description (`SetEntryDescription`).
    It is refused on imported entries with the use case's message.
- **Errors during an edit:**
  - A refused edit shows the use case's message, and the cell editor stays
    open with what the user typed, so it can be corrected or cancelled.
  - A no-op edit writes nothing and says that nothing changed.
  - A value that does not parse is refused before any use case runs, with a
    message naming the field.

## Goals

- **The TUI runs and stays up.**
  - Testable: `kohle-tui` starts against a ledger made by `kohle-cli init`
    and shows the accounts screen.
  - Testable: against a ledger one migration behind, it exits with the
    CLI's `LedgerBehind` message.
- **Part 1: the reports match the CLI.**
  - Testable: on a scratch ledger, the net-worth view shows the same totals
    as `kohle-cli net-worth`, and the budget view shows the same rows as
    `kohle-cli budget`.
  - Testable: an account statement shows exactly the lines
    `entries-in-period` lists for the same account and period.
  - Testable: browsing every screen leaves `list-operations` unchanged.
- **Part 2: import through the TUI is the CLI's import.**
  - Testable: importing a synthetic statement through the TUI writes the
    same entries as `import-statement` on a copy of the same ledger, and
    `list-operations` shows one group.
  - Testable: importing into an account that does not exist shows the error.
    The TUI stays open, and nothing is written.
- **Part 3: edits and undo work, and errors don't kill the TUI.**
  - Testable: renaming an account to a name another live account has shows
    the duplicate-name error. The editor stays open, the TUI keeps running,
    and nothing is written.
  - Testable: renaming Groceris to Groceries, then pressing undo, shows
    Groceris again. Redo shows Groceries.
  - Testable: moving an account under a parent that has postings is refused
    with `MoveAccount`'s message.
  - Testable: on a reader device, the undo key and every edit are refused
    with the `DeviceIsReader` message.
- **No regressions.** Every CLI command gives exactly today's output.
- **Docs.** A TUI guide page lists the screens, the key bindings and the
  reader-device behaviour, using fictional data. The `kohle-tui` description
  in `AGENTS.md` stops saying "currently unwired".

## Non-Goals

- **Editing rules, caps or recurrence rules in the TUI.** They stay edited
  through `edit-rules` / `apply-rules` and the cap and sampling commands.
- **A text editor docked in the TUI** for rule files and other complex
  objects. This is a long-term idea, not designed here.
- **Export** of any kind. Kohle has no export today.
- **Deleting rows**, or retiring accounts and units. Removing a row means
  undoing the group that created it.
- **A screen for unclassified lines, or reclassifying from the TUI.** The
  user did not name it. It is a candidate follow-up.
- **Recording entries** (`record`, `record-split`), splits, transfer joins,
  remittance completion or other corrections from the TUI.
- **Positions, realised gains and net-worth history as tables.** Charts of
  net-worth history, spending and budget overshoot are the separate
  `tui-graphs` brief.
- **Watching the ledger for changes** made outside the TUI. The refresh key
  covers this.
- **Running the TUI on a phone or tablet**, or reading a synced snapshot
  remotely.
- **New use cases for domain behaviour.** The TUI reaches the domain only
  through existing use cases, plus whatever list use cases are needed to
  return row dataclasses.

## Technical Approach

- **Stack:** Python 3.12, `uv`, Textual (pinned at 7.5.0), and the layering
  and `Result` values described in `AGENTS.md`. No migration is expected.
- **Shape of a call.** Every use case is a `UnitOfWork` subclass built with a
  `Session` and run once through `.execute(...)` (`kohle/infrastructure/uow.py`).
  `DbTransaction` commits or rolls back, then closes the session. The CLI
  builds one per operation from the `make_session` factory, and the TUI does
  the same. `KohleApp` already receives that factory from `open_ledger`.
- **What the current controller gets wrong.** These are what the rebuild
  replaces:
  - `TableController` calls `list_use_case(uow)` as a function and uses
    `UnitOfWork` as a context manager, but `UnitOfWork` has neither
    `__enter__` nor `__exit__`.
  - `commit_edit` and `handle_append` call `unwrap()` on the error path.
  - `TableControllerBuilder.build()` unwraps its options unconditionally, and
    it drops `edit_policies`.
  - `populate_columns` returns one dict keyed to the last column instead of
    one dict per column.
  - `populate_rows` wraps the whole `Result` in `Result.err`.
- **Row dataclasses.**
  - List use cases such as `ListAccount`, `ListUnits` and
    `QueryJournalByPeriod` return ORM instances today.
  - The report use cases (`ValuedNetWorth`, `QueryBudget`) already return
    dataclasses.
  - The table layer needs row dataclasses at the use-case boundary.
- **Reader guard.** The CLI's guard sits in `KohleCommand.invoke`
  (`ledger_mode(config) == "reader"`). The TUI needs the same check in front
  of every write action.
- **Import.**
  - The CLI loads plugins (`load_plugins`) and calls
    `plugin.import_statement(file)` in `cli.py`, and only then
    `ImportStatement`.
  - That orchestration currently lives in the CLI. The TUI must reach the
    same sequence without copying it.
- **Field-update use cases** come from `edit-and-update`: `RenameAccount`,
  `SetAccountIban`, `MoveAccount`, `RenameUnit`, `RenameSplitGroup` and
  `SetEntryDescription`, each `execute(id, value)` returning `Edited`. Undo
  and redo come from `kohle/use_cases/operations.py` (`Undo`, `Redo`,
  `ListOperations`).
- **Places this touches:**
  - `kohle/app/tui/`, which is largely rewritten;
  - `kohle/infrastructure/model_serde.py`, deleted;
  - `kohle/domain/models.py`;
  - the list use cases that gain row dataclasses;
  - a shared app-layer module for parsing values;
  - possibly a shared app-layer home for the import orchestration;
  - `docs/` (a new TUI page) and `AGENTS.md`.
- **Suggested slices.** Each one stands alone, in this order:
  1. Delete the dead code. Build the app shell with screens, palette,
     footer, error display and reader detection. Add the accounts tree view
     on the read side of the new table layer.
  2. The account statement view.
  3. The net-worth and budget views.
  4. Import (part 2).
  5. Undo, redo and the history screen.
  6. Cell edits for account name, IBAN and parent, with the fuzzy picker,
     plus the edit-specific error behaviour.
  7. Entry description edits in the statement view.

  The TUI guide page grows with each slice.

### Left to the architect

- How the screens are laid out, and which keys are bound.
- How the generic table layer is structured, and whether its editing state
  machine is kept.
- Which list use cases gain row dataclasses, and their fields.
- Whether the from/to range uses two typed fields or a calendar picker, if
  typed fields prove unfriendly.
- How a file is chosen for import: a path input or a file browser.
- Where the shared value parsers and the import orchestration live.
- How part-by-part behaviour is tested, for example with Textual's pilot.

## Resolved Questions (user, 2026-12-06)

- **Graphs** get their own brief, `dev/inbox/tui-graphs.md`. They are not
  part of this feature.
- **"Ledger" as its own table:** no separate whole-ledger view. Per-account
  statements cover it.
- **Unit and split-group renames:** stay CLI-only in this feature.
- **Adding rows:** adds stay CLI-only in this feature.
- **Reporting:** net worth and the budget are in scope as read-only views.
