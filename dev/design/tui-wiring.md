# Design: TUI wiring

Spec: `dev/specs/tui-wiring.md` (frozen).
Issues: `dev/issues/153`–`161`.

Precedents, cited by short name:

- **EU**: `dev/design/edit-and-update.md` (the edit use cases this binds to)
- **UD**: `dev/design/undo-delete-edit.md` (undo, redo, the trail, the write guard)
- **MC**: `dev/design/multi-currency-and-fx.md` (the no-regression oracle pattern)
- **PF**: `dev/design/price-fetcher-plugin.md` (`call_price_plugins`: plugin calls outside the transaction)

Layering per `AGENTS.md` stays `app -> use_cases -> services ->
infrastructure/domain`. Only services touch a `Session`. Functions return
`Result[T, E]`; domain errors are `Exception` subclasses used as values.

**Revision (2026-12-06).** The first version of this design deleted the
user's table editor and replaced it with declaration dataclasses checked by a
test. That editor is `TableController`, its builders and build errors, the
editing state machine and the in-place cell editor. The user rejected the
deletion: "a generic type safe controller for all tables is useful". This
version keeps that abstraction and adapts it to the spec (§3, with the
old-to-new mapping in §3.6). What changed elsewhere follows from that:

- the text editor is in place again, not a modal (§3.5);
- `escape` and the gating of the global keys go through the state machine
  (§2.6, §3.4);
- the structural guards check that every table builds (§8.3).

The rejected first version is recorded under Alternatives rejected (§10), so
it is not proposed again.

**Upstream state this design assumes.**

- The spec is in `dev/specs/` and frozen. It, issues 153–161 and the test
  sites (`f838889`) are committed on the `tui-wiring` branch.
- Where the spec or the issues are silent, underspecified or contradict each
  other, §12 lists it. Each item says what this design assumes until the user
  answers. Nothing there is decided silently.
- The issues are not edited here. §11 says which criteria a slice inherits
  from an earlier one.

---

## 1. Summary of the shape

| Concern | Decision | § |
|---|---|---|
| App structure | One `Shell` screen: header, `TabbedContent` with six views, status bar, footer. Modal screens for the fuzzy picker and the palette; the text editor is in place (§3.5). Global keys live on `Shell`, not on the App, so a modal suppresses them, and `check_action` does while a table is editing or filtering (§3.4). | 2 |
| The one seam to the use cases | `KohleApp.read(thunk)` and `KohleApp.write(thunk, said)`. Each thunk is `UseCase(app.make_session()).execute(...)`. `write` checks the reader refusal first, shows errors, and reloads the current view. Nothing else opens a use case's `Result`. | 2.4 |
| Startup | `startup() -> Result[KohleApp, Exception]` reads config, resolves and opens the ledger; `main()` prints `Error: <message>` and exits 1 on failure, exactly as the CLI prints it. | 2.1 |
| Generic table layer | The user's table editor, kept and adapted. `TableController[R]` is generic over a frozen row dataclass. `TableControllerBuilder` builds it from `EditPolicyBuilder` and `ColumnEditorBuilder`, and returns every declaration mistake at once as `TableEditorBuildFailed`. One widget, `TableEditor[R]`, has vim keys, tree mode, a `/` filter, cursor persistence and a `navigation` / `filtering` / `editing` state machine. Views read; the controller renders and binds edits. No serde, no `RowAdder`. | 3 |
| Edits | A `ColumnEditor` binds a column to an edit use-case class (`execute(id, value) -> Result[Edited, E]`). `TableController.request_edit` runs it as `UseCase(make_session()).execute(...)` through `KohleApp.write`. The text editor is the in-place `TableCellEditor`, which stays open with the typed text on any refusal. Parent is chosen in a modal `FuzzyPicker` with a `(top level)` choice. IBAN clears through `ctrl+x`. | 3.3–3.5 |
| Row dataclasses | `ListAccount` returns `AccountRow`. `QueryJournalByPeriod` returns `StatementLine`. New `QueryAccountStatement(account_id, start, end)` returns `Statement`. Reports and `ListOperations` are unchanged; the two report views flatten into app-layer rows. | 4 |
| Date ranges | Two typed fields (`RangeBar`), parsed by the shared `parse_date`. No calendar picker. Statement steps with `[` / `]` by its own inclusive length. Budget uses the CLI's defaults and validation through the shared `budget_range`. | 5.2, 5.4, 6.1 |
| Import | A form: plugin `Select`, account `Input`s with suggestions, typed path. The orchestration moves to `kohle/app/importing.py` and the CLI calls it too. No file tree. | 5.5, 6.2 |
| Shared app-layer modules | `kohle/app/parsing.py` (value parsers, range rules, the max-age default), `kohle/app/importing.py` (plugin then `ImportStatement`), `kohle/app/texts.py` (wording both frontends print). The CLI's existing helpers move there unchanged. | 6 |
| Reader devices | `KohleApp.reader: DeviceIsReader \| None`, set once at startup. `write` refuses with it before calling the thunk. `e` refuses before opening an editor. | 7 |
| Concurrency | Single-threaded: every use case runs synchronously on Textual's event loop. No workers. | 10 |
| Tests | Textual pilot through `asyncio.run` (no new dependency), `time_machine` for today, the existing fixtures and write guard. Structural guards: imports, layering, `unwrap` placement, every table builds, reader completeness. A CLI output oracle captured before the first CLI change. | 8 |
| Migrations | None. | – |

**New files**

| File | Contents | Slice |
|---|---|---|
| `kohle/app/tui/widgets/table_editor/fuzzy_picker.py` | `FuzzyPicker` | 159 |
| `kohle/app/tui/widgets/range_bar.py` | `RangeBar` | 154 |
| `kohle/app/tui/colours.py` | the two colour styles (§2.8) | 153 |
| `kohle/app/tui/views/__init__.py` | `View` base, with `TABLES` | 153 |
| `kohle/app/tui/views/accounts.py` | `AccountsView`, `accounts_table` | 153, 159 |
| `kohle/app/tui/views/statement.py` | `StatementView`, `statement_table` | 154, 160 |
| `kohle/app/tui/views/net_worth.py` | `NetWorthView`, `HoldingRow`, `holdings_table`, `subtotals_table` | 155 |
| `kohle/app/tui/views/budget.py` | `BudgetView`, `BudgetLine`, `budget_table` | 156 |
| `kohle/app/tui/views/import_statement.py` | `ImportView` | 157 |
| `kohle/app/tui/views/history.py` | `HistoryView`, `history_table` | 158 |
| `kohle/app/parsing.py` | §6.1 | 154 (grows in 156, 157) |
| `kohle/app/importing.py` | §6.2 | 157 |
| `kohle/app/texts.py` | §6.3 | 155 (grows each slice) |
| `docs/tui.md` | The guide's "Terminal interface" page | 153 (grows each slice) |
| `tests/tui_helpers.py` | pilot runner and readers (§8.1) | 153 |
| `tests/tui_wiring_baseline.py`, `tests/fixtures/tui_wiring_baseline.txt` | CLI output oracle, captured from pre-feature code (§8.4) | 153, second commit |
| `tests/test_table_controller.py` | the builders, the controller and the state machine, without Textual (§8.2) | 153, grows in 159 |
| `tests/test_tui_*.py`, `tests/test_parsing.py`, `tests/test_importing.py` | §8, §11 | per slice |

**Deleted (153, first commit):**

- `kohle/infrastructure/model_serde.py` and `tests/test_model_serde.py`;
- `__get_policy__` and the `model_serde` import in `kohle/domain/models.py`;
- `SerializationFailed` in `kohle/infrastructure/infra_errors.py`, whose only
  user is the old `populate_rows`;
- `kohle/app/tui/provider.py`, `kohle/app/tui/screens/` and
  `kohle/app/tui/styles/`;
- `kohle/app/tui/widgets/dialog/` and `widgets/tabbed_pane/`: two `DemoApp`s
  and an unused `ListDialog` (§12 G16);
- in `widgets/table_editor/`: `row_adder.py`, the third `DemoApp`, and the
  `DebitCategory` / `debit_categories` imports in `table_editor.py`;
- the `AppPalleteCommands` copy in `tui.py`.

The rest of `widgets/table_editor/` is kept and adapted (§3.6).
`python-statemachine` stays a dependency: the Deutsche Bank plugin and
`TableEditorStateMachine` use it.

**Changed:** `kohle/app/tui/tui.py` (rewritten);
`kohle/app/tui/widgets/table_editor/` (`table_controller.py`,
`table_edit_policy.py`, `column_editor.py`, `table_editor_build_errors.py`,
`table_editor.py`, all kept and adapted, §3.6); `kohle/app/cli/cli.py`
(calls the shared modules; output unchanged); `kohle/use_cases/accounts.py`
(`AccountRow`), `journal.py` (`StatementLine`, `Statement`,
`QueryAccountStatement`); `kohle/domain/domain_errors.py`
(`UnknownImporterPlugin`); `tests/test_journal_use_cases.py` (`line.unit.identifier`
becomes `line.unit`); `docs/mkdocs.yml`, `docs/getting-started.md`; `AGENTS.md`, `README.md`.

**The existing patterns this follows.**

- **One use case per user action, built from the session factory** — the
  CLI's `UseCase(make_session()).execute(...)`, with the TUI holding the same
  factory `open_ledger` returns.
- **Read-only use cases leave no trace** (lazy `OperationGroup`), so browsing
  needs no special handling to keep `list-operations` unchanged.
- **Plugin calls run before and outside the transaction** (PF:
  `call_price_plugins`, which takes the loaded plugins as an argument and does
  not catch a plugin that raises).
- **Name lookups stay in the CLI; use cases the TUI calls are keyed by id**
  (EU §10.2). The TUI's rows carry ids.
- **The reader refusal happens before any use case or plugin runs**
  (`_KohleCommand.invoke`).
- **The no-regression oracle captured from pre-feature code** (MC §12.1,
  `tests/pre_feature_baseline.py`, `tests/undo_baseline.py`).
- **Registries that tests iterate**, like `test_reader.py`'s `_WRITE_ARGV`, so
  a new write path cannot slip past the guard (§8.3).
- **The user's table editor** (`widgets/table_editor/`): builders that take
  sub-builders' `Result`s, one controller per table, and a state machine for
  the widget's modes (§3).

---

## 2. Startup and the shell (issue 153)

### 2.1 Startup

```python
# kohle/app/tui/tui.py
def startup() -> Result[KohleApp, Exception]:
    loaded = load_device_config()                       # BadConfigFile
    ...
    path, mode = ledger_path(config), ledger_mode(config)
    opened = open_ledger(path, mode)                    # LedgerMissing / LedgerBehind / LedgerAhead / ...
    ...
    reader = DeviceIsReader(config.path) if mode == "reader" else None
    return Result.ok(KohleApp(opened.unwrap(), path, reader))

def main() -> None:
    started = startup()
    if started.is_err:
        sys.exit(f"Error: {started.unwrap_err()}")
    started.unwrap().run()
```

- **The same steps and messages as the CLI**: config, then path, then
  `open_ledger`, which checks the revision. `Error: ` is the prefix click puts
  on a `ClickException`, so stderr is byte-identical to the CLI's for the same
  failure, and the exit code is 1. No screen is constructed on failure.
- **`startup` is separate from `main`** so the pilot can run the App that a
  real start would build, against a ledger made by `kohle-cli init`, without
  calling `.run()`.
- **Not shared with `_KohleCommand.invoke`.** The CLI interleaves its reader
  refusal between reading config and opening the ledger, per command. The TUI
  opens the ledger for reading on every device. A shared function would need a
  flag for the difference and saves three calls (§10, Alternatives).

### 2.2 Layout

```
 kohle  ~/.local/share/kohle/kohle.db                                   READER
 Accounts │ Statement │ Net worth │ Budget │ Import │ History
┌──────────────────────────────────────────────────────────────────────────┐
│ account                 type       IBAN                       parent     │
│ ▾ Assets                asset      -                          -          │
│   ▸ Savings             asset      DE89 3704 0044 0532 0130 00 Assets    │
│   Checking              asset      -                          Assets     │
│ Groceries               expense    -                          -          │
└──────────────────────────────────────────────────────────────────────────┘
 Renamed account Groceris to Groceries
 1 Accounts 2 Statement 3 Net worth 4 Budget 5 Import 6 History  e edit  ⏎ statement  / filter  r refresh  u undo  ^r redo  : palette
```

- **Header**: one `Static` docked top: `kohle`, the ledger path, and a
  `READER` badge on a reader device. Textual's `Header` cannot hold a badge.
- **Tab bar**: the tabs of a `TabbedContent`, one `TabPane` per view.
- **Status bar**: one `Static` above the footer. It shows the last message or
  error until the next one replaces it. Errors are red. See §12 G7 for long
  messages.
- **Footer**: Textual's `Footer`, which lists the bindings of the focused
  widget and its ancestors. Only bindings meant for the user have `show=True`.
- **CSS is inline** (`DEFAULT_CSS` on each class), not a `.tcss` file:
  `setuptools` packages `.py` files only, so a stylesheet would need
  package-data configuration for no gain at this size.

### 2.3 Shell and the view registry

```python
# kohle/app/tui/tui.py
VIEWS: tuple[tuple[str, str, str, type[View]], ...] = (
    ("accounts",  "Accounts",  "1", AccountsView),
    ("statement", "Statement", "2", StatementView),
    ("net-worth", "Net worth", "3", NetWorthView),
    ("budget",    "Budget",    "4", BudgetView),
    ("import",    "Import",    "5", ImportView),
    ("history",   "History",   "6", HistoryView),
)
```

- **One tuple per screen** gives its tab, its number key and its palette
  command. A view is added to the tuple in the slice that builds it; the
  shell's tab bar, keys and palette follow.
- **`Shell(Screen)`** composes the header, the tabs, the status bar and the
  footer, and holds the global bindings (§2.6). `KohleApp.get_default_screen`
  returns it.
- **`View(Vertical)`** (`views/__init__.py`) is the base of the six views.
  Its one method, `reload()`, is what the shell calls when the view is shown,
  on `r`, and after a write. Each view loads only through `app.read`, once
  per reload, and passes rows to its tables. Its class attribute `TABLES`
  lists the functions that declare its tables (§3.1), for the structural test
  (§8.3).
- **The name `VIEWS`**, not `SCREENS`: `App.SCREENS` is Textual's registry of
  installable screens.

### 2.4 `KohleApp.read` and `KohleApp.write`: the one seam

```python
class KohleApp(App):
    def __init__(self, make_session: Callable[[], Session], ledger: Path,
                 reader: DeviceIsReader | None) -> None: ...

    def read[T](self, call: Callable[[], Result[T, Exception]]) -> T | None:
        """Run one read use case. An error is shown in the status bar and
        returned as None, so the caller clears what it showed."""

    def write[T](self, call: Callable[[], Result[T, Exception]],
                 said: Callable[[T], str]) -> Exception | None:
        """Refuse on a reader before `call` runs. Otherwise run it; show
        `said(value)` or the error; on success reload the current view.
        Returns the error, which an editor shows beside its input."""
```

- **A thunk per call** (`lambda: ListAccount(app.make_session()).execute()`)
  is the CLI's shape, one session and one transaction per action. The import
  thunk passes the factory itself (§6.2), because the plugin must run before
  any session exists.
- **This is where every `Result` from a use case is opened.** Views receive a
  value or `None`; editors receive `None` or the error. A structural test
  (§8.3) holds `unwrap` and `unwrap_err` in `kohle/app/tui/` to `startup`,
  `main`, `read` and `write`, plus the two places the table layer opens its
  own build `Result`s (§3.2, §3.4).
- **The status text is the error's own `str`**, the same text the CLI puts
  after `Error: `. Nothing branches on the error's type. `LedgerBusy` and the
  wrapped unexpected exceptions from `DbTransaction` are shown the same way.
- **A failed load clears the view.** Showing the previous rows under an error
  would present stale data as current.
- **After a successful write the current view reloads.** If that reload
  fails, the status shows `<said> — refresh failed: <error>`, so the user is
  not told the write failed when it did not.
- **The table controller binds; `read` and `write` open.** A
  `TableController` builds an edit's use case,
  `UseCase(make_session()).execute(id, value)`, and returns its `Result`
  unopened. `TableEditor` passes that call to `write` as the thunk (§3.3). So
  the reader refusal, the status bar and the reload have one home. The spec's
  "the table controller never opens a `UnitOfWork`" holds because nothing in
  `kohle/app/tui/` imports `DbTransaction`, `DbTransactionContext`,
  `UnitOfWork` or a service (§8.3).

### 2.5 Freshness

| Trigger | What reloads |
|---|---|
| A tab becomes active (`TabbedContent.TabActivated`), including the first one at mount | that view |
| `r` | the current view |
| A successful write (import, edit, undo, redo) | the current view; others reload when shown |

Nothing watches the file (spec Non-Goal). A view's own state (statement
account and range, budget range, filter text, collapsed rows, cursor row)
survives reloads; only the rows are replaced.

### 2.6 Keys

**Global** (on `Shell`, shown in the footer):

| Key | Action | Slice |
|---|---|---|
| `1`…`6` | Accounts, Statement, Net worth, Budget, Import, History | 153 (each view's key arrives with its view) |
| `h` / `left`, `l` / `right` | previous / next tab, when the focused widget does not use the key (the accounts tree and text inputs do) | 153 |
| `r` | refresh the current view | 153 |
| `escape` | back (below) | 153 |
| `:` (`colon`), `ctrl+p` | command palette | 153 |
| `q`, `ctrl+q` | quit | 153 |
| `u` | undo the newest group in the ledger (History: the selected group) | 158 |
| `ctrl+r` | redo | 158 |

**In every table** (`TableEditor`, §3.4): `j`/`down`, `k`/`up`, `gg`/`home`,
`G`/`end`, `/` filter, `enter` choose. Tree mode adds `h`/`left` (collapse, or
go to the parent) and `l`/`right` (expand). Tables with several editable
columns add `w` / `b` (next / previous column). `e` edits (159).

**Per view**: Accounts `enter` opens the statement; Statement `f` (edit the
range), `[` / `]` (shift it), `e`; Budget `f`; Import `tab` / `shift+tab`
between fields and `enter` in the file field to import; History `u` undoes the
selected group.

- **Why number keys.** On the accounts tree `h` and `l` collapse and expand,
  as the spec says, so another key must switch tabs there. `1`–`6` are one
  stroke from anywhere and read naturally in the footer.
- **Why `w` / `b` for columns.** `h` / `l` belong to the tree; `tab` moves
  focus between a view's inputs and its table. `w` / `b` are vim's next and
  previous word.
- **`gg`.** Textual has no key sequences. `TableEditor` binds `g` to set a
  pending flag; a second `g` jumps to the top, and any other key clears it.
- **`escape` goes back**, first match wins:
  1. a modal (picker, palette) closes, writing nothing;
  2. a table that is not navigating sends `cancel` (§3.4): an open cell editor
     closes, writing nothing, and an open `/` filter closes and clears;
  3. focus in a range input returns to the view's table, discarding unapplied
     range text;
  4. otherwise the previous tab is shown. The shell keeps a stack of tabs: any
     switch pushes the tab left, `escape` pops. At the bottom of the stack
     `escape` does nothing; it never quits.
- **`r` for refresh**, not `ctrl+l`: one stroke, and distinct enough from
  `ctrl+r` (redo) that a slip only refreshes.
- **Undo and redo are on `Shell`, not on the App.** Textual keeps App
  bindings active under a modal and Screen bindings it does not. So under the
  picker and the palette they are off by construction. Under the in-place
  editor and the filter, `Shell.check_action` turns them off (§3.4). Either
  way, `u` and `ctrl+r` typed during an edit never undo or redo.
- **Key names** in Textual: `colon`, `slash`, `left_square_bracket`,
  `right_square_bracket`, `G`, `g` (checked against `textual.keys` 7.5.0).

### 2.7 The command palette

`KohleApp.get_system_commands` yields, in order: one command per `VIEWS`
entry (`Accounts` … `History`), `Refresh`, `Undo`, `Redo` (from 158), then
Textual's own `Keys` and `Quit`. Textual's `Theme` and `Screenshot` are not
offered: theming waits for the January release. The undo and redo commands go
through `write`, so the reader refusal applies to them too. Both old
`AppPalleteCommands` providers are deleted; `SystemCommand` needs no
`Provider` subclass.

### 2.8 Colour

Two Rich styles, defined once in `kohle/app/tui/colours.py`: `ERROR = "red"` (errors,
overshoot) and `ESTIMATE = "#ffbf00"` (amber: stale and estimated values).
The History view dims groups that cannot be undone (`dim` is a weight, not a
colour). Nothing else is coloured.

---

## 3. The generic table layer

The user's table editor in `kohle/app/tui/widgets/table_editor/` is kept and
adapted, not replaced (Revision; §3.6). Each table is one `TableController[R]`,
generic over the frozen row dataclass `R` it shows. `TableControllerBuilder[R]`
builds it from an `EditPolicyBuilder[R]` and one `ColumnEditorBuilder` per
editable column. One widget, `TableEditor[R]`, shows any controller's rows.

| Module (`widgets/table_editor/`) | Holds | Slice |
|---|---|---|
| `table_controller.py` | `TableController[R]`, `TableControllerBuilder[R]` | 153; `editor`, `request_edit` 159 |
| `table_edit_policy.py` | `EditPolicy[R]`, `EditPolicyBuilder[R]` | 153 |
| `column_editor.py` | `EditsById`, `ColumnEditor[R, V]`, `ColumnEditorBuilder[R, V]` | 159 |
| `table_editor_build_errors.py` | the build errors and `TableEditorBuildFailed` | 153; the editor errors 159 |
| `table_editor.py` | `TableEditor[R]`, `TableEditorStateMachine`, `TableCellEditor`, `CellGeometry`, `CellContext` | 153; editing 159 |
| `fuzzy_picker.py` | `FuzzyPicker` | 159 |
| `row_adder.py` | deleted (§3.6) | 153 |

### 3.1 Declaring a table

The accounts table as it stands after 159:

```python
# kohle/app/tui/views/accounts.py
def accounts_table(make_session: Callable[[], Session]
                   ) -> Result[TableController[AccountRow], TableEditorBuildFailed]:
    return (
        TableControllerBuilder.for_model(AccountRow, key="id")
        .tree(parent="parent_id")
        .edit_policy(
            EditPolicyBuilder.for_model(AccountRow)
            .visible(["name", "type", "iban", "parent_id"])
            .headers({"name": "account", "iban": "IBAN", "parent_id": "parent"})
            .render("type", lambda row: row.type.name)
            .render("parent_id", lambda row: row.parent_name or "-")
            .readonly(["type"])
            .build()
        )
        .editor("name", ColumnEditorBuilder
                .for_use_case(RenameAccount, AccountRow, key="id", said=renamed_said)
                .build())
        .editor("iban", ColumnEditorBuilder
                .for_use_case(SetAccountIban, AccountRow, key="id", said=iban_said)
                .clearable()
                .build())
        .editor("parent_id", ColumnEditorBuilder
                .for_use_case(MoveAccount, AccountRow, key="id", said=moved_said)
                .choices(parent_choices)
                .build())
        .build(make_session)
    )
```

- **Each view module declares its tables as functions like this one.** Its
  `View` class lists them in `TABLES`, which the structural test iterates
  (§8.3). In 153 the accounts table has three columns (account, type, IBAN),
  all read-only, and no editors. 159 adds the parent column (§12 G3) and the
  editors, and shrinks `readonly` to `type`.
- **Columns come from the dataclass fields.**
  - `visible` names fields of `R` in display order.
  - `headers` relabels some of them; the default header is the field name.
  - `render` replaces the default rendering (the value as text, `None` as
    `-`). It may read other fields: History's `undoable` column renders from
    `undoable` and `undone_by`, and the statement's `is_debit` column renders
    `dr` / `cr`.
  - Colour is a render that returns a styled `Text` (§2.8).
- **`readonly` stays explicit**, as in the user's builder. A visible column is
  editable unless listed, and an editable column must have exactly one editor
  (§3.2). So a read-only table lists its columns in both (§12 G17).
- **Edits are declared in the app layer and bound to use-case classes.**
  `ColumnEditorBuilder.for_use_case(cls, R, key=…, said=…)` takes:
  - the class itself;
  - `key`, the field of `R` holding the id its `execute(id, value)` is keyed
    by (`id` for accounts, `entry_id` for statement lines);
  - `said`, the status text after `Ok`, built from the CLI's sentences in
    `kohle/app/texts.py`. It gets the row, the `Edited` and the shown text of
    the new value: the typed text, or the picked choice's label, because
    `MoveAccount`'s `Edited` holds ids and the message names the parent.

  The optional settings are fluent: `clearable()` lets `ctrl+x` submit `None`,
  and `choices(fn)` makes the editor a picker (§3.5). The required settings
  are factory arguments, so they cannot be missing and need no build error for
  it. The user's `.key()` step moves there.
- **No `parse` hook.** Every field editable in this feature is text, stored as
  typed or trimmed by its use case (§12 G6). The first editable column whose
  value is not text adds `ColumnEditorBuilder.parse(fn)`, where `fn` is a
  `Callable[[str], Result[V, ParseError]]` from `kohle/app/parsing.py`.

### 3.2 The builders: every mistake, as a value

- **Every builder's `build()` returns `Result[X, TableEditorBuildFailed]`.**
  `TableEditorBuildFailed(what, errors)` carries every mistake found, not the
  first. Its `str` names the table or editor (`AccountRow table`,
  `RenameAccount editor`) and lists the mistakes.
- **`TableControllerBuilder` takes the sub-builders' `Result`s**, as the user's
  builder did. `absorb` keeps the value, or extends the builder's error list
  with the sub-builder's errors. It is the one place in the builders that
  opens a `Result`.
- **`build(make_session)` returns the controller or every error collected.**
  It checks what is left, then either returns the controller, with the edit
  policies passed to it, or returns all the errors at once.
- **Slots are `X | None` attributes checked in `build`, not `Option`s.** The
  spec's defect was `build()` unwrapping its options unconditionally. A
  `None` check that appends an error makes that unrepresentable.
- **Checks run in `build`, so the order of the fluent calls no longer
  matters.** `EditPolicyBuildOrderConflict` goes. `visible` keeps the declared
  order; the old builder collected it into a set.
- **Building never calls `make_session`.** The structural test builds every
  table with a factory that fails the test if called (§8.3).

| Error | Raised when | By | Fate |
|---|---|---|---|
| `NotAFrozenRowDataclass(row_type)` | `R` is not a frozen dataclass, or is an ORM mapped class | all three builders | new |
| `UnknownColumnsRequested(columns, operation)` | a name is not a field of `R`: in `visible`, `headers`, `render` or `readonly`, the row key, the tree parent, an editor's column or an editor's key | all three | kept |
| `NoVisibleColumns` | `visible` is empty or never called | `EditPolicyBuilder` | renamed from `NoEditableColumns`, since that is what it detected |
| `MissingEditPolicy` | `edit_policy` is never given | `TableControllerBuilder` | replaces `MissingSerdePolicy` |
| `MultipleEditPolicy` | `edit_policy` is given twice | `TableControllerBuilder` | kept; it was declared and never raised |
| `MissingColumnEditor(column)` | an editable column has no editor | `TableControllerBuilder` | new, 159 |
| `EditorOnReadonlyColumn(column)` | an editor is bound to a read-only or invisible column | `TableControllerBuilder` | new, 159 |
| `MultipleColumnEditor(column)` | two editors are bound to one column | `TableControllerBuilder` | new, 159; the old builder overwrote silently |
| `NotAnEditUseCase(use_case)` | `execute` does not take exactly an id and a value | `ColumnEditorBuilder` | new, 159; the user's `inspect.signature` check, kept |
| `TableEditorBuildFailed(what, errors)` | the `Err` of every `build()` | – | new |

Deleted with what they guarded:

- `MultipleSerdePolicy` and `MissingSerdePolicy` go with serde.
- `MultipleListUseCase` and `MissingListUseCase` go because the controller has
  no lister (§3.3).
- `MultipleAddUseCase`, `MissingAddUseCase` and `NotAllArgsBound` go with
  `RowAdder`.
- `EditPolicyBuildOrderConflict` goes because order no longer matters.
- `UnknownArgument`, `NotAFunction` and `MappingFailed` go because there is no
  argument binding any more: EU's `execute(id, value)` is positional.

### 3.3 `TableController[R]`

```python
# table_controller.py
class TableController[R: DataclassInstance]:
    def populate_columns(self) -> tuple[EditPolicy[R], ...]:
        """One per visible column, in declared order."""
    def populate_rows(self, rows: Sequence[R]) -> list[tuple[str, list[RenderableType]]]:
        """Each row's key and its cells, in the order given."""
    def key_of(self, row: R) -> str: ...
    def parent_of(self, row: R) -> str | None: ...            # tree mode only
    def editor(self, column: str) -> ColumnEditor[R, Any] | None: ...
    def request_edit[V](self, row: R, column: str, value: V) -> Result[Edited[V], Exception]:
        return self.editors[column].invoke(self.make_session(), row, value)

# column_editor.py
class ColumnEditor[R, V]:
    def invoke(self, session: Session, row: R, value: V) -> Result[Edited[V], Exception]:
        return self.use_case(session).execute(getattr(row, self.key), value)
```

- **Generic over a frozen row dataclass.**
  - `R` is bound to `_typeshed.DataclassInstance`, imported under
    `TYPE_CHECKING`; PEP 695 bounds are evaluated lazily. So mypy rejects an
    ORM class where the table is declared.
  - The builder checks frozenness at build, and rejects mapped classes.
  - `render` functions are `Callable[[R], RenderableType]`, so mypy checks
    their attribute access.
  - `Result` is invariant in `E`, so every seam that accepts any use case's
    `Result` is generic in the error type too: `EditsById[V, E: Exception]`,
    `KohleApp.read[T, E: Exception]` and `KohleApp.write[T, E: Exception]`.
- **Edits take the typed row.** `request_edit` reads the id from the row's own
  field, so the use case gets the `int` it is keyed by. The old path passed
  the `DataTable`'s string row key as the id.
- **One use case per action, built here and opened elsewhere.**
  `request_edit` is `UseCase(make_session()).execute(id, value)`, once per
  call. The controller never opens a `UnitOfWork` and never imports
  `kohle.infrastructure.uow`. It also never opens the `Result` it returns:
  `TableEditor` hands `request_edit` to `KohleApp.write` as the thunk. So the
  reader refusal, the status bar and the reload keep one home (§2.4).
- **`populate_columns` returns one `EditPolicy` per column.** That fixes the
  spec's defect, one dict keyed to the last column. The entry is typed rather
  than a `dict[str, str]`, so the widget reads `header` and `readonly` as
  checked attributes (§12 G18).
- **`populate_rows` renders the rows it is given. It does not read.**
  - A view's one read can feed more than one table and a summary. Net worth's
    holdings, subtotals and strip all come from one `ValuedNetWorth`. The
    statement's heading and lines come from one `QueryAccountStatement`.
  - A lister on each controller would either read twice per refresh, in two
    transactions that can disagree, or pass the rest out by side effect.
  - So each view reads once through `app.read` and passes rows to its tables
    (§12 G15).
  - With no `Result` in `populate_rows`, the old defect of wrapping it in
    `Result.err` has nowhere to recur.
- **Immutable after build.** The controller holds the row type, key, tree
  parent, policies, editors and the factory. None of it changes, so a view
  keeps its controller for the App's lifetime.
- **Gone**: `request_add`, because adds stay CLI-only, and `request_delete`,
  which raised `NotImplementedError` and is not a TUI action.

### 3.4 `TableEditor[R]` and its state machine

`TableEditor[R](Container)` is the one table widget. It holds no ledger
knowledge. Its controller declares the table, its view gives it rows, and its
edits go to `app.write`.

```python
class TableEditorStateMachine(StateMachine):
    navigation = State(initial=True)
    filtering = State()
    editing = State()

    edit = navigation.to(editing)
    filter = navigation.to(filtering)
    filtered = filtering.to(navigation)
    committed = editing.to(navigation)
    cancel = editing.to(navigation) | filtering.to(navigation)
```

| State | Entered by | Keys | Left by |
|---|---|---|---|
| `navigation` | start | the table keys (§2.6); the shell's global keys are live | `e` sends `edit`; `/` sends `filter` |
| `filtering` | `/` | typing filters; the shell's keys are off | `enter` sends `filtered` and keeps the filter; `escape` sends `cancel` and clears it |
| `editing` | `e` on an editable cell, not on a reader device | typing edits, or the picker's keys; the shell's keys are off | an `Ok` write sends `committed`; `escape` sends `cancel`. A refused write sends nothing, so the table stays in `editing` with the typed text |

- **What changed from the user's machine.** `appending`, `ctrl_a`,
  `submit_one` and `submit_append` go with adds. `filtering` is new: it is the
  other mode in which an `Input` inside the table owns `enter` and `escape`.
  `ctrl_e` becomes `edit`, because the key is now `e`.
- **Transitions no longer call the controller.** The old `on_submit_edit`
  committed inside the transition, which had already left `editing`. So a
  refusal could not keep the editor open. Now the widget writes first and
  sends `committed` only on `Ok`. The callbacks only show and hide:
  - `on_enter_editing` shows the `TableCellEditor` or pushes the
    `FuzzyPicker`;
  - `on_exit_editing` hides it and refocuses the table;
  - `on_enter_filtering` and `on_exit_filtering` do the same for the filter
    input.
- **The state gates the keys.**
  - `TableEditor.check_action` enables `e`, `/` and the movement keys only in
    `navigation`, and `escape` only outside it.
  - `Shell.check_action` disables the global actions while the current view's
    table is not navigating (`TableEditor.busy`). Those are tab switching,
    `h` / `l`, `r`, back, `u` and `ctrl+r`.
  - `KohleApp.check_action` does the same for the App's priority `ctrl+p`
    palette binding.
  - The focused `Input` already consumes printable keys. The gating covers
    `ctrl+r`, `escape` and `ctrl+p`, which an `Input` does not consume.
  - So the table can neither reload nor change tab under an open editor or
    filter.
- **An illegal event raises `TransitionNotAllowed`**, python-statemachine's
  default. The keys are gated by the state, so only a TUI bug can send one,
  and a bug is not a `Result` (§12 G8).

The rest of the widget:

- **Rows in, rows shown.** `show(rows: Sequence[R])` replaces the rows. It
  restores the cursor to the same key when that row still exists, else to the
  same index, clamped. A rename that re-sorts the tree keeps the cursor on the
  renamed account.
- **Cursor**: a cell cursor when the table has more than one editable column
  (Accounts), else a row cursor. On a row cursor, `e` edits the row's one
  editable column.
- **Bindings**: the inner `DataTable` is declared with
  `inherit_bindings=False`, and `TableEditor` declares every table key (§2.6).
  So on non-tree tables `left` and `right` reach the shell and switch tabs,
  instead of moving `DataTable`'s column cursor.
- **Tree mode** (`.tree(parent=…)`):
  - Rows are laid out depth first, siblings in the order given. The accounts
    view passes them sorted by name, as `list_accounts_service` already
    returns them.
  - The first column is indented two spaces per level, with `▾` / `▸` on
    parents.
  - A set of collapsed keys survives reloads. Everything starts expanded.
  - `h` collapses a parent, or moves to the parent from a leaf or a collapsed
    row. `l` expands.
- **Filter** (`/`): a one-line input under the table.
  - Rows whose rendered cells contain the text, case-insensitively, stay. In
    tree mode their ancestors stay too, expanded.
  - `enter` keeps the filter and returns to the table. `escape` clears it.
  - The filter is reapplied on reload.
- **`enter`** posts `TableEditor.RowChosen(row)`. The view decides what it
  means.
- **`e`**:
  - On a reader device it refuses with the reader message before the state
    changes (§7).
  - On a read-only column it says `<header> cannot be edited`.
  - On a table with no editable column it is disabled and absent from the
    footer.
  - Otherwise it records the row, column and cell geometry in a `CellContext`
    and sends `edit`.
- **A failed build is shown, not raised.** `TableEditor` takes the builder's
  `Result`. On `Err` it shows `str(err)` in red in place of the rows, and
  `show` does nothing; the TUI runs on. `TableEditor.__init__` and
  `TableControllerBuilder.absorb` are the only places the table layer opens a
  `Result` (§8.3).

### 3.5 Editing

| Step | Text (`TableCellEditor`, in place) | Picker (`FuzzyPicker`, modal) |
|---|---|---|
| Opens | over the cursor cell, pre-filled with the row's field as text (`""` for no IBAN), not the rendered cell, which carries the tree indent and `▾` | a filter input over an `OptionList` of `choices(rows, row)`; `(top level)` first; the current parent highlighted |
| Keys | `enter` saves, `escape` cancels, `ctrl+x` clears (only when `clearable`) | type to filter, `up` / `down`, `enter` chooses, `escape` cancels |
| Submits | `app.write(lambda: controller.request_edit(row, column, text), said)`; `ctrl+x` submits `None` | the same with the chosen value |
| Err | the error in the status bar; the table stays in `editing`; the input keeps the typed text and focus | the same; the picker stays open with its filter text and highlight |
| Ok, changed | `committed`: the editor hides, the status shows `said(...)`, and the view has reloaded | the picker dismisses; the rest is the same |
| Ok, no-op (`changed` false) | `committed`; the status is the CLI's "…; nothing changed" sentence; nothing was written (EU §2.2) | the same |

- **The text editor stays in place, as the user built it.**
  - It keeps the user's `TableCellEditor`, and it gives the state machine its
    job. With a modal, "editing" would also be "a modal is on the stack": two
    records of one fact.
  - The old editor's misplacement was a layout defect, not a reason to leave
    the cell. The `Input` sat in the container's vertical flow below the
    table, so its offset was measured from there.
  - It is now `position: absolute` (Textual 7.5) on layer `above`, placed at
    the cursor cell's region minus the scroll offset. The region comes from
    the arithmetic in `_get_context`: the render widths of the columns to the
    left, then the header height plus the row index. That is what
    `DataTable._get_cell_region` computes for a table without row labels.
  - The cursor cell is scrolled into view before the editor opens. The editor
    re-anchors when the table scrolls or resizes.
  - A pilot test checks the editor's region against the cursor cell after the
    table has scrolled right and down. That catches drift on a Textual
    upgrade.
  - Its width is the column's, but at least 24 cells, so an IBAN typed into a
    narrow column stays readable. It overlays the cells to its right.
  - The accepted costs are the anchoring code and the shell gating by
    `check_action` (§3.4), which a modal gives for free.
- **The picker is a modal.** A choice among every account needs room for a
  list. A list anchored at a cell would need flip-up logic near the bottom of
  the table, and Textual's own fuzzy choice, the command palette, is a modal.
  Being a screen, it also suppresses the shell's keys.
  - The table stays in `editing` while the picker is open.
  - The picker gets an `attempt(value, label) -> Exception | None` callback
    and dismisses itself only when that returns `None`.
  - Its dismiss result sends `committed` or `cancel`.
- **The picker's choices come from the rows already loaded**: every account
  except the row itself, labelled by name, after `("(top level)", None)`.
  - Scoring uses Textual's `textual.fuzzy.Matcher`.
  - A stale list is harmless: `MoveAccount` re-validates by id, and a vanished
    parent gives `AccountIdNotFound`.
  - Which parents are allowed is left to `MoveAccount`, so the tree rules keep
    one definition (EU §8). The picker excludes only the account itself.
- **IBAN cleared by `ctrl+x`, not by an empty field.**
  - The spec asks for an explicit way. An empty IBAN is refused by
    `SetAccountIban` (`EmptyIBAN`), as by the CLI. EU §14's note "the TUI maps
    an emptied cell to `None`" is superseded (§10, Alternatives).
  - `ctrl+x` is `Input`'s own cut binding, and the focused widget's bindings
    are checked first. So `TableCellEditor` declares its clear binding with
    `priority=True`. Its `check_action` enables it only when the column is
    `clearable`; elsewhere `ctrl+x` still cuts.
- **`TableCellEditor`'s messages.** It keeps `CellEdited(value: str | None)`,
  sent on `enter`, or on `ctrl+x` with `None`. `CellEditCancelled` goes:
  `escape` is now one `TableEditor` binding, gated by the state, that cancels
  both editing and filtering. The old `on_key` handler let `escape` reach the
  shell's back as well.

### 3.6 What became of the user's table editor

| Old piece | Fate | What changed, and why |
|---|---|---|
| `TableController[T, E]` | kept as `TableController[R]` | It is generic over the row dataclass. `populate_columns` returns one `EditPolicy` per column. `populate_rows` renders the rows given to it (§3.3). `request_edit` builds `UseCase(make_session())`. `with UnitOfWork(...)`, `list_use_case(uow)`, `request_add` and `request_delete` go. |
| `TableControllerBuilder` | kept | `for_model(R, key)`, `tree`, `edit_policy`, `editor`, `absorb`, `build(make_session)`. `absorb` accumulates instead of stopping at the first error; `build` returns every error and passes `edit_policies` on. `serde`, `lister` and `adder` go. |
| `EditPolicy`, `EditPolicyBuilder` | kept | Columns come from `dataclasses.fields(R)` instead of the serde policy. `visible` keeps order. `headers` and `render` are added and `readonly` is kept. The checks move to `build`. |
| `ColumnEditor`, `ColumnEditorBuilder` | kept | `for_fn(fn)` becomes `for_use_case(cls, R, key, said)`. `invoke(session, row, value)` runs `cls(session).execute(<the row's key field>, value)`. `bind(source, dest)` goes, since EU's `execute(id, value)` is positional. `clearable` and `choices` are added. The `inspect.signature` check is kept as `NotAnEditUseCase`. |
| `table_editor_build_errors.py` | kept, pruned and extended | §3.2 |
| `TableEditorStateMachine` | kept, with states `navigation`, `filtering` and `editing` | §3.4 |
| `TableCellEditor`, `CellGeometry`, `CellContext` | kept | The editor is absolutely positioned and pre-filled from the row. `CellContext` also carries the row and column being edited. `ctrl+x` clears. The table's `escape` binding replaces `CellEditCancelled`. |
| `TableEditor` | kept and extended | Vim keys, tree mode, filter, cursor persistence and `RowChosen` are added, and it takes the build `Result`. The `ctrl+e`, `ctrl+a` and `ctrl+d` bindings go; `e` edits. |
| `Option` in the builders | replaced by `X \| None` | §3.2 |
| `logging.basicConfig(...)` at import, in `table_controller.py` and `table_editor.py` | deleted | It configures the root logger of every process that imports the module, tests included. Textual's `log` needs no setup. |
| `RowAdder`, `RowAdderBuilder`, `AddArgumentBinding` (`row_adder.py`) | deleted | See below. |
| `DemoApp`; the `DebitCategory` / `debit_categories` imports | deleted | spec |
| `Record`, `Serializer`, `RecordFlattener`, `SerdePolicy` (`model_serde.py`), `SerializationFailed` | deleted | spec: rows are dataclasses, and columns are their fields |

- **Why `RowAdder` does not survive.**
  - Adds stay CLI-only (spec, Resolved Questions). It would have no caller and
    no test, which is the half-finished code the global rules forbid.
  - It is also built on what goes: `invoke(uow, record)` takes a serde
    `Record` and a `UnitOfWork` as an argument.
  - When adds come to the TUI, the pattern is here to follow (§10, Extension
    points): an `adder` on the builder, from a `RowAdderBuilder` over the add
    use-case class, plus an `appending` state and the old multi-column entry.
- **Why the reversal.** The first version argued that the controller's
  remaining job was `KohleApp.read` and `write`. That missed what the user
  values: one typed object per table, which a widget can be generic over, and
  declaration mistakes returned as values when the table is built. The
  controller now does the per-table part: columns, rendering and edit
  bindings. `read` and `write` keep the per-App part: the status bar, the
  reader refusal and the reload.

---

## 4. Row dataclasses at the use-case boundary

| Use case | Returns | Fields | Slice | Other callers |
|---|---|---|---|---|
| `ListAccount` (`accounts.py`) | `list[AccountRow]` (was `list[Account]`) | `id: int`, `name: str`, `type: AccountType`, `iban: str \| None`, `parent_id: int \| None`, `parent_name: str \| None` | 153 | CLI `list-accounts`: `_account_tree_rows` reads `id`, `name`, `parent_id`, `iban`, `type.name`, all present, so the CLI code and output are unchanged. `tests/test_accounts.py` reads `.name`. |
| `QueryJournalByPeriod` (`journal.py`) | `list[StatementLine]` (was `list[JournalLine]`) | `line_id`, `entry_id`, `entry_date`, `description`, `counterparty: str \| None`, `is_debit`, `quantity`, `unit: str`, `value`, `price_unit: str \| None` | 154 | CLI `entries-in-period` reads these instead of ORM attributes; output unchanged. `tests/test_journal_use_cases.py` changes `line.unit.identifier` to `line.unit`. |
| **`QueryAccountStatement`** (`journal.py`, new) | `Statement(account: str, lines: list[StatementLine])` | as above, plus the account's current name | 154 | TUI only |
| `ListOperations` | `list[GroupView]`, unchanged | already a frozen dataclass; the History table shows `group_id`, `created_at`, `label`, and an undo column rendered from `undoable` / `undone_by`. `changes` is not a column. | – | – |
| `ValuedNetWorth`, `QueryBudget` | unchanged | the views flatten the report into `HoldingRow` / `BudgetLine` (§5.3, §5.4) | – | – |
| `ListUnits`, `ListChildAccounts` | unchanged | no TUI screen shows them (unit and group renames stay CLI-only) | – | – |

**Why `QueryAccountStatement` beside `QueryJournalByPeriod`.**

- The TUI holds an account **id** (the row it came from) and **dates** (it
  shifts them with `[` / `]`). A name-keyed query fails after a rename, from
  the TUI or the CLI, until the statement is reopened.
- `QueryJournalByPeriod` is keyed by name and by the text the user typed, and
  its errors quote that text: `End date 20260301 precedes start_date …`
  prints the input as typed, and `date.fromisoformat` accepts compact forms.
  Moving its parsing into the CLI and keying it by id would print the
  canonical date instead, a CLI output change.
- **Both run one private function**,
  `_period_lines(ctx, account_id, start, end, start_text, end_text)`: the
  `start >= end` refusal, `query_lines_by_period_service`, and the mapping to
  `StatementLine`. "The view shows exactly the lines `entries-in-period`
  lists" therefore holds by construction. `QueryAccountStatement` passes
  `start.isoformat()` and `end.isoformat()` as the texts and reads the account
  with `account_by_id_service` (`AccountIdNotFound`).
- **`Statement.account`** keeps the statement's heading current after a rename
  without a second query.

**Why `AccountRow.parent_name`.** A column renders from its row alone, and
the parent column (§12 G3) shows the parent's name. `ListAccount` already
holds every account and maps ids to names in one pass.

**Why the report views flatten in the app layer** rather than gaining row use
cases. A report is not a list: it has sections, totals and subtotals that the
summary strips need from the same transaction. The spec records that the
report use cases "already return dataclasses", and the CLI flattens the same
reports in its own layer. The flattening is a pure function per view, tested
without Textual.

---

## 5. Screens

### 5.1 Accounts (153; edits 159)

- **Data**: `ListAccount`, read by the view. **Table**: `accounts_table`
  (§3.1): key `id`, tree on `parent_id`. The columns are account (`name`),
  type (`type`, rendered `type.name` as the CLI does), IBAN (`iban`) and
  parent (`parent_id`, rendered from `parent_name`). `None` renders `-`.
- **Keys**: tree keys; `enter` opens the account's statement (the shell
  switches to Statement and pushes Accounts on the back stack); `e` on name,
  IBAN or parent (159).
- **Edits (159)**:

  | Column | `ColumnEditor` | `said` (texts.py, the CLI's sentences) |
  |---|---|---|
  | account (`name`) | `RenameAccount`, key `id` | `Renamed account A to B` / `Account B already has that name; nothing changed` |
  | IBAN (`iban`) | `SetAccountIban`, key `id`, `clearable` | `Set the IBAN of A to X` / `Cleared the IBAN of A` / `A already has that IBAN; nothing changed` / `A has no IBAN; nothing changed` |
  | parent (`parent_id`) | `MoveAccount`, key `id`, `choices` | `Moved A under P` / `Moved A to the top level` / `A is already under P; nothing changed` / `A is already at the top level; nothing changed` |
  | type | none (`readonly`) | `type cannot be edited` |

### 5.2 Statement (154; edit 160)

- **Layout**: a heading (`Statement: <account>`), a `RangeBar` (from, to),
  the table. Before any account is opened the view shows `Open an account's
  statement with enter on the Accounts screen.` and loads nothing.
- **Data**: `QueryAccountStatement(account_id, start, end)`. One read fills
  both the heading and the table (§3.3).
- **Columns** (`statement_table`): date (`entry_date`), description, side
  (`is_debit`, rendered `dr` / `cr`, §12 G2), quantity, unit. Row cursor. The
  row key is `line_id`; the editor's key is `entry_id`. Every column is
  read-only until 160.
- **Range**: two typed fields. `f` focuses `from`; `tab` moves to `to`;
  `enter` in either applies. Both are parsed by `parse_date("from", …)` /
  `parse_date("to", …)`; a parse error is shown in the status bar and nothing
  is queried. The use case refuses `start >= end` with the CLI's
  `EndDatePrecedesStartDateError` message (§12 G10). `escape` puts back the
  applied range.
- **Stepping**: `]` moves to `[end + 1, end + 1 + (end - start)]`, `[` to
  `[start - 1 - (end - start), start - 1]`: the same inclusive length,
  adjacent, never overlapping, never snapped. It steps from the applied
  range, not from unapplied text.
- **Default range**: §12 G1. Opening another account keeps the current range.
- **Edit (160)**: `.editor("description",
  ColumnEditorBuilder.for_use_case(SetEntryDescription, StatementLine,
  key="entry_id", said=…))`. The `said` texts are `Set the description of
  entry N` / `Entry N already has that description; nothing changed`. An
  imported entry is refused by the use case (`ImportedEntryDescription`) and
  the editor stays open.

### 5.3 Net worth (155)

- **Data**: `ValuedNetWorth(today, DEFAULT_MAX_AGE_DAYS)`, as of
  `date.today()`. No period control.
- **Summary strip**: `Net worth 12345.67 at market · 12000.00 at cost · as of
  2026-12-06 · <estimates line>`. The estimates line is the CLI's
  (`2 of 5 holdings estimated (1 stale, 1 at cost)`), amber when any holding
  is estimated. Both totals are shown because the spec's goal compares "the
  same totals" and the CLI prints both.
- **Holdings table**: `HoldingRow(section, unit, quantity, price, quoted_in,
  price_date, market_value, at_cost, flag, estimated)`, built by
  `holding_rows(report)` from `own` then `receivables`, with the CLI's section
  names. `flag` is the CLI's status text when the close is stale or missing
  (`stale (2026-11-20)`, `no price (at cost)`) and empty otherwise; flagged
  rows render `market_value` and `flag` amber.
- **Subtotals table**: rows are `Subtotal` itself (currency, native, euro;
  already flat and frozen). Hidden when empty, as the CLI prints nothing then.
- **One read feeds all three**: the strip, `holdings_table` and
  `subtotals_table` are filled from the same `ValuedNetWorth` value (§3.3).
- **Numbers**: base-currency amounts to 2 places as the CLI; a currency
  unit's price to 8 places as the CLI; quantities in full (`f"{q.normalize():f}"`),
  since a table column has no reason to round a fractional holding.

### 5.4 Budget (156)

- **Range**: a `RangeBar` pre-filled with the CLI's defaults (1 January of
  the `to` year, today). An emptied field means its default. Both fields go
  through `parse_date`, then `budget_range(start, end, today)` (§6.1), which
  returns the CLI's messages: `to: 2027-01-01 is after today`, `from:
  2026-12-10 is after the last date 2026-12-06` (§12 G12). No stepping.
- **Data**: `QueryBudget(start, end, today)`.
- **Table**: `BudgetLine(account, start, end, cap, spent, over, note,
  is_over)`, built by `budget_lines(report, start, end)`: one per
  `BudgetRow`, then `Unclassified Expense` and `(uncapped)` with the range as
  their dates, exactly the rows and order of `kohle-cli budget`. `note` is
  the shared `budget_note(row)`. Overshoot (`is_over`) renders `over/under`
  and `note` red.
- **Summary strip**: `Spent X of Y capped, <from> to <to>`, `X` red when it
  exceeds `Y`. What X and Y sum is §12 G5.

### 5.5 Import (157)

- **Form**: plugin (`Select` over `load_plugins()`'s names, sorted), cash
  account (`Input` with `SuggestFromList` over account names from
  `ListAccount`, case-insensitive), instrument account (same, optional,
  labelled "instrument account (trades only)", §12 G4), file (`Input`), and an
  `Import` button. `enter` in the file field also imports.
- **Why typed accounts, not `Select`s.** The spec lists "an unknown account"
  among the failures to show; a select makes it unreachable. Suggestions
  remove most of the typing.
- **Typed path, no file tree.** `parse_path("file", text)`: trimmed, `~`
  expanded (no shell does it here), relative to the TUI's working directory,
  empty refused. Existence is not checked first: the plugin's own
  `StatementUnreadable` message covers a missing or unreadable file, as the
  contract requires.
- **Submit**: `write(lambda: import_statement_file(app.make_session, plugins,
  plugin, path, cash, instrument or None), said=import_done_text)`. On
  success the status says `Import succeeded, N entries imported`, the file
  field clears, and the other fields stay for the next file.
- **No plugins installed**: the status shows the CLI's `No plugins found` and
  the button is disabled.

### 5.6 History (158)

- **Data**: `ListOperations`, newest first.
- **Columns**: group, time (local, `%Y-%m-%d %H:%M`, the CLI's), label, undo
  (the CLI's `not undoable` / `undone by N` / empty). Groups that cannot be
  undone are dimmed (§12 G11).
- **`u`** undoes the selected group: `Undo.execute(group_id)`. The global `u`
  (newest live write) is shadowed here, so on this screen `u` always acts on
  what the cursor shows. `ctrl+r` is the global redo.
- **After undo or redo** the status shows the CLI's `Undid group 5: <label>` /
  `Redid group 5: <label>`; a refusal shows the `UndoBlocked` text naming the
  blocking groups.

---

## 6. Shared app-layer modules

All three sit in `kohle/app/`, beside `cli/` and `tui/`, because both
frontends import them and neither owns them. Moving the CLI's existing code
into them is a pure move: same functions, same strings, so CLI output is
byte-identical (§8.4 checks it).

### 6.1 `kohle/app/parsing.py`: what the user typed, or left out

```python
@dataclass(frozen=True, slots=True)
class ParseError(Exception):
    field: str
    text: str
    expected: str                               # "a valid decimal", "a date YYYY-MM-DD", ...
    @property
    def problem(self) -> str: return f"{self.text!r} is not {self.expected}"
    def __str__(self) -> str: return f"{self.field}: {self.problem}"

def parse_decimal(field, text) -> Result[Decimal, ParseError]           # CLI DECIMAL
def parse_date(field, text) -> Result[date, ParseError]                 # strict %Y-%m-%d
def parse_effective_from(field, text) -> Result[date, ParseError]       # "start" or a date; CLI EFFECTIVE_FROM
def parse_path(field, text) -> Result[str, ParseError]                  # TUI import

@dataclass(frozen=True, slots=True)
class RangeError(Exception):
    field: str                                  # "from" | "to"
    problem: str                                # the CLI's text
    def __str__(self) -> str: return f"{self.field}: {self.problem}"

def budget_range(start: date | None, end: date | None, today: date) -> Result[tuple[date, date], RangeError]

DEFAULT_MAX_AGE_DAYS = 7
```

- **The CLI becomes an adapter.** `DecimalParamType.convert` and
  `EffectiveFromType.convert` call the parsers and `self.fail(err.problem,
  …)`; `problem` is today's exact text. `budget_cmd` calls `budget_range` and
  raises `click.BadParameter(err.problem, param_hint=f"--{err.field}")`.
  `MAX_AGE_DAYS` defaults to `DEFAULT_MAX_AGE_DAYS`.
- **The TUI shows `str(err)`**, which names the field (`from: '2026-13-01' is
  not a date YYYY-MM-DD`), as the spec requires of a value that does not
  parse.
- **Not moved**: `_parse_line` and `_parse_share` parse the CLI's own argument
  grammar (`ACCOUNT:QUANTITY:UNIT:PRICE:SIDE`), not values, and the TUI
  records nothing. click's `DateTime` options on `budget`'s and
  `net-worth-history`'s `--from` / `--to` keep click's own invalid-format
  message, which a shared parser would change.
- **Separate from `kohle/infrastructure/value_codec.py`**, as the spec says:
  the codec is lossless storage for the trail; this module reads what people
  type, with messages.

### 6.2 `kohle/app/importing.py`: the import orchestration

```python
def import_statement_file(
    make_session: Callable[[], Session],
    plugins: Mapping[str, StatementImporterPlugin],
    plugin_name: str,
    statement_path: str,
    cash_account: str,
    instrument_account: str | None,
) -> Result[int, Exception]:
    plugin = plugins.get(plugin_name)          # None -> UnknownImporterPlugin ("Plugin not found")
    rows = plugin.import_statement(statement_path)   # Err -> the plugin's ImportError
    return ImportStatement(make_session()).execute(cash_account, rows, instrument_account)
```

- **The caller loads the plugins** (`load_plugins()`), as `fetch-prices` does
  for `call_price_plugins`. The TUI loads them when the Import view is shown
  and passes the same mapping it listed; tests pass a mapping holding a fake
  plugin.
- **The session is made only after the plugin succeeds**, so a plugin error
  opens no session and writes nothing, and the plugin never runs inside a
  transaction.
- **`UnknownImporterPlugin`** (`domain_errors.py`, beside
  `UnknownPricePlugin`) prints `Plugin not found`, the CLI's exact text today.
- **The CLI keeps its argument checks** (at most one instrument account,
  `click.Path(exists=True)`), then calls this function and prints
  `import_done_text(n)`.
- **Not a use case**: use cases receive a session, not a factory, and the
  plugin must run before any transaction opens (PF).

### 6.3 `kohle/app/texts.py`: what both frontends say

| Function | Moved from `cli.py` | Used by the TUI in |
|---|---|---|
| `market_status(row) -> str \| None` | the status half of `_market_columns` | 155 |
| `estimates_line(summary)` | `_estimates_line` | 155 |
| `OWN_ACCOUNTS`, `RECEIVABLES` | `_net_worth_rows` section names | 155 |
| `budget_note(row) -> str \| None` | the note expression in `budget_cmd` | 156 |
| `import_done_text(count)`, `NO_PLUGINS` | `import_statement`, `list_importer_plugins` | 157 |
| `group_time(group)`, `undo_status(group)`, `reverted_text(reverted)` | `_operation_rows`, `_undo_status`, `_reverted_text` | 158 |
| `renamed_account_text`, `set_iban_text`, `moved_account_text`, `set_description_text` | the echo lines of the four edit commands | 159, 160 |

- **Why share wording.** The spec requires the TUI's messages to be the CLI's
  for the same failure; for successes and no-ops the CLI's sentences already
  exist and are documented. One definition means `cli-output-polish` and
  `cli-command-naming` change each sentence once.
- **Use cases stay free of wording** beyond what they already hold (labels,
  error `__str__`).

---

## 7. Reader devices

- **One value, set at startup**: `KohleApp.reader = DeviceIsReader(config.path)`
  when `ledger.mode = "reader"`, else `None`. Its text is the CLI's.
- **Every write goes through `KohleApp.write`**, which shows `str(reader)` and
  returns before calling the thunk. The thunk is the only place a write use
  case or an importer plugin is reached, so no use case and no plugin runs.
  That covers the import button, `u`, `ctrl+r`, History's `u`, the palette's
  Undo and Redo, and every cell edit.
- **`e` refuses before opening an editor**, so the user is not invited to
  type an edit that cannot be saved. `write`'s check is still the guarantee.
- **Reads are unaffected.** The factory is opened `mode=ro` on a reader, as
  for the CLI, so a read works and a write that somehow bypassed the guard
  would still fail in SQLite.
- **The header's `READER` badge** tells the user before they try.

---

## 8. Testing

### 8.1 How the TUI is driven

- **Textual's pilot**: `async with app.run_test(size=(140, 40)) as pilot`,
  `await pilot.press(...)`, then read the widgets.
- **No async test plugin.** `tests/tui_helpers.py` has `drive(app,
  scenario)`, which runs `asyncio.run(...)` inside an ordinary test, so the
  existing synchronous fixtures (`session_factory`, `write_config`,
  `run_init`, the autouse `write_guard`) work unchanged. It also has
  `table_rows(app, view_id) -> list[list[str]]` (plain text of every visible
  cell), `status(app) -> str`, and `cli(args, obj)` for side-by-side checks.
- **The App under test** is either `KohleApp(session_factory, Path("test.db"),
  reader=None)` over the in-memory fixture, for most behaviour, or
  `startup().unwrap()` against a file ledger made by `kohle-cli init`, for the
  startup and reader tests.
- **Today** is pinned with `time_machine.travel(<day>, tick=True)`.
  time-machine does not touch the monotonic clock Textual's loop runs on, and
  `tick=True` keeps timers moving. If the first slice finds an interaction,
  the fallback is `conftest.pin_today`'s approach: patch `date` in the view
  modules.
- **Checking the CLI side by side**: the same session factory goes to
  `CliRunner().invoke(cli, args, obj=session_factory)`, and the test compares
  the TUI's cells with the CLI's rows split on runs of two or more spaces.

### 8.2 Pure tests (no Textual)

`tests/test_parsing.py` (each parser, each message, `budget_range`'s defaults
and both refusals), `tests/test_importing.py` (unknown plugin, plugin error,
no session made on plugin error, success through a fake plugin),
`holding_rows`, `budget_lines`, the stepping arithmetic, and the use-case
tests for `QueryAccountStatement` (§11, 154).

`tests/test_table_controller.py` covers the table layer without Textual:

- each build error;
- several errors returned from one build;
- the order of the fluent calls not mattering, and `visible` keeping its
  order;
- `populate_columns` giving one `EditPolicy` per visible column;
- `populate_rows`' default and custom rendering;
- `request_edit` constructing the bound use case once per call, with a fresh
  session from the factory, and passing the row's typed id and the value (a
  fake use case records them);
- the state machine's transitions: a refusal leaves it in `editing`, and an
  illegal event raises.

### 8.3 Structural guards (`tests/test_tui_structure.py`)

| Guard | Holds | From |
|---|---|---|
| Every module under `kohle.app.tui` imports | the dead `debit_categories` imports cannot come back unnoticed | 153 |
| `kohle.app.tui` imports nothing from `kohle.services`, `kohle.infrastructure.uow`, `kohle.infrastructure.transaction_context` | the layering, and "the controller never opens a `UnitOfWork`" | 153 |
| `unwrap` / `unwrap_err` appear in `kohle/app/tui/` only in `startup`, `main`, `KohleApp.read`, `KohleApp.write`, `TableControllerBuilder.absorb` and `TableEditor.__init__` (AST scan) | "no `unwrap()` on an error path": the first four open use-case `Result`s, and the last two open build `Result`s right after checking `is_err` | 153 |
| Every table in every view's `TABLES` builds `Ok`, given a session factory that fails the test if called | the declarations are right, since the builder checks fields, frozenness, ORM classes and editors (§3.2); building opens no session | 153 |
| No class under `kohle.app.tui` declares a `ctrl+d` or `ctrl+a` binding in its own `BINDINGS` | delete and add are not TUI actions. Inherited bindings are not scanned: Textual's `Input` binds `ctrl+a` (home) and `ctrl+d` (delete right) as text keys inside the cell editor | 159 |
| The `UnitOfWork` subclasses referenced by `kohle.app.tui` and `kohle.app.importing` split into a read set and a write set, and the write set is exactly `{ImportStatement, Undo, Redo, RenameAccount, SetAccountIban, MoveAccount, SetEntryDescription}`, each driven by the reader test | a new write path cannot skip the reader test, as `_WRITE_ARGV` does for the CLI | 161 (the set grows per slice) |
| Every footer-shown key (`show=True`) appears in `docs/tui.md` | the guide lists the keys | 161 |

### 8.4 The CLI output oracle

- **`tests/tui_wiring_baseline.py`** drives every CLI command whose code path
  this feature touches, on its success and refusal paths: `list-accounts`;
  `entries-in-period` (rows, unknown account, two bad dates, reversed range);
  `net-worth`, `balance`, `positions`; `budget` (default, explicit range, end
  after today, start after end, bad date text); `import-statement` (success,
  unknown plugin, unreadable file, unknown account, trades with no instrument
  account); `list-importer-plugins`; `list-operations`; `undo` / `redo`
  (success and refused); the four edit commands (changed and no-op); `set-cap`
  and `move-state` with a bad `--from`; `record` with a bad decimal.
- **Captured in 153's second commit, right after the deletion and before any
  CLI change,** from pre-feature code into
  `tests/fixtures/tui_wiring_baseline.txt`, and compared byte for byte by every
  later slice's suite. Its module docstring says, as the others do, not to
  edit the script without recapturing from pre-feature code.

---

## 9. Docs

- **`docs/tui.md`, "Terminal interface"**, in the nav after "Getting started".
  No `console` blocks: the harness runs only `kohle-cli`, and a `$ kohle-cli`
  line outside one is a problem, so CLI commands are named inline in backticks.
  Starting it is shown in an `sh` fence (`kohle-tui`). Fictional accounts and
  amounts throughout; a plain-text sketch of a screen is allowed.
- **It grows with each slice**: 153 starting, the shell, the keys, Accounts,
  reader behaviour, errors; 154 Statement; 155 Net worth; 156 Budget; 157
  Import; 158 History and undo/redo; 159 editing accounts; 160 editing a
  description.
- **`docs/getting-started.md`**: "kohle is a command line tool" gains one
  sentence pointing to the TUI page (153).
- **`docs/undo.md`**: one sentence that `u` / `ctrl+r` in the TUI are `undo` /
  `redo` (158).
- **`AGENTS.md` (153)**, replacing "is currently unwired":

  > `kohle-tui` is a Textual application over the same use cases: it browses
  > accounts, statements, net worth and the budget, imports statements, edits
  > account names, IBANs and parents and entry descriptions, and undoes and
  > redoes. Each user action is one use-case call through `KohleApp.read` or
  > `KohleApp.write`, which refuses writes on a reader device. Code both
  > frontends share (value parsing, the import orchestration, the wording they
  > print) lives in `kohle/app/`.

  The sentence lists only what has landed; 153 writes the browsing part and
  each later slice extends it.
- **`README.md`**: the roadmap bullet "A terminal interface (the TUI, which is
  not wired up yet) … for tables and graphs" becomes a bullet for the
  `tui-graphs` brief (charts in the TUI), since the roadmap follows
  `dev/inbox/`; the feature list gains the TUI (§12 G14).

---

## 10. The decision categories

### State and data lifecycle

- **One user action is one use-case call is one transaction**, and a write is
  at most one `OperationGroup`, so one undo step. `DbTransaction` commits or
  rolls back and closes the session; the TUI holds the factory and nothing
  else between actions.
- **Import is two steps, and only the second writes**: the plugin reads the
  file (no session exists yet), then `ImportStatement` runs in one
  transaction. A failure in either leaves the ledger exactly as it was, which
  `ImportStatement` already guarantees for the second.
- **Every TUI write is an ordinary labelled group**, indistinguishable from
  the CLI's (the label is set by the use case and names the command). Undo,
  redo and `list-operations` treat them the same. Nothing records which
  frontend made a write (§12 G13).
- **A write and the reload after it are two transactions.** The write stands
  if the reload fails; the status says so (§2.4).
- **TUI-only state is in memory and disposable**: tab stack, status text,
  each view's range, filter, collapsed rows, cursor key and table mode
  (navigating, filtering, editing). Nothing is persisted, so nothing about it
  needs to be reversible or auditable.
- **Nothing to replay.** The TUI adds no persistent format.

### Error propagation

| Seam | Representation | Who knows what |
|---|---|---|
| use case → `KohleApp.read` / `write` | `Result[T, E]` (domain errors, `LedgerBusy`, wrapped unexpected exceptions from `DbTransaction`) | `read` / `write` know only `is_err` and `str` |
| `read` → view | `T \| None` | a view knows it got nothing, never why |
| `write` → `TableEditor` | `Exception \| None` | on an error the table stays in `editing` and the status bar shows `str(err)`; it never branches on the type |
| builders → `TableEditor` | `Result[TableController[R], TableEditorBuildFailed]`, every mistake at once | the widget shows `str(err)` in place of its rows; nothing raises |
| typed text → value | `ParseError` / `RangeError` from `kohle/app/parsing.py` | shown before any use case runs |
| plugin → orchestration | the plugin's `ImportError` value, passed through unchanged | the TUI shows its `str`, as the CLI does |
| startup → process | `Error: <str(err)>` on stderr, exit 1 | as click does |
| raised exceptions (TUI bugs, a plugin breaking its contract, a broken plugin installation in `load_plugins`) | not caught; Textual exits with the traceback | PF precedent: a plugin that raises is a bug (§12 G8) |

- **The TUI never builds an error from another error's type.** The errors it
  constructs are `DeviceIsReader`, at startup, and the build errors, which
  describe its own declarations.
- **The CLI's messages are reused, not re-derived** (§6.3), so the "same text
  as the CLI" requirement has one definition per message.

### Concurrency and ownership

- **Single-threaded.** Every use case runs synchronously inside a Textual
  message handler on the event loop. There are no workers or threads.
  Textual handles key events one at a time, so at most one action is in
  flight and a response can never land on a view that has moved on.
- **Cost of that choice.** A write blocked by another process waits up to
  `BUSY_TIMEOUT_SECONDS` (30 s) with the UI frozen, then shows `LedgerBusy`.
  Reports on a large ledger on a Pi 3 freeze the UI while they compute.
  Accepted for now; §10 Extension points says what a move to workers needs.
- **Ownership**:
  - `KohleApp` owns the session factory, the ledger path, the reader refusal
    and the status text.
  - `Shell` owns the tab stack.
  - Each view owns its range and its controllers.
  - Each `TableEditor` owns its rows, collapse set, filter, pending `g`,
    state machine and the `CellContext` of an open edit.
  - A `TableController` holds nothing mutable.
  - The cell editor and the picker own their typed text.

  No state is shared between views. A view that needs another's data reloads
  it through a use case. The state machine keeps a table from reloading or
  losing its tab while it is not navigating (§3.4).
- **Other processes** (the CLI, cron's `fetch-prices` on the Pi) write while
  the TUI runs. SQLite serialises them. The TUI's view can be stale until it
  is shown again or refreshed (spec: no watching). An edit on a stale row is
  by id; the use case re-validates and a vanished row gives `…IdNotFound`.
  Undo and redo act on the newest group in the whole ledger, which may be one
  a CLI made; that is the spec's intended behaviour.

### Reuse

**Used, not rebuilt:**

- the use cases as they are: `ValuedNetWorth`, `QueryBudget`,
  `ImportStatement`, `Undo`, `Redo`, `ListOperations`, the four edit use
  cases and their `Edited` results; `ListAccount` and `QueryJournalByPeriod`
  with new return types;
- `load_device_config`, `ledger_path`, `ledger_mode`, `open_ledger`,
  `DeviceIsReader`, `load_plugins`;
- the CLI's parsers, defaults and sentences, moved to `kohle/app/` rather
  than copied;
- the user's table editor in `widgets/table_editor/`, adapted (§3.6);
  `python-statemachine`, already a dependency, for its state machine;
- Textual: `DataTable`, `TabbedContent`, `Input` with `SuggestFromList`,
  `Select`, `OptionList`, `ModalScreen`, `Footer`, `SystemCommand`,
  `textual.fuzzy.Matcher`;
- tests: `session_factory`, `write_config`, `write_init_toml`, `run_init`, the
  write guard (it patches `DbTransaction.execute`, so every TUI write is
  checked too), `time_machine`, `test_schema_check.py`'s way of making a
  ledger one revision behind, the Deutsche Bank and simple-broker fixtures.

**Introduced for the next piece of work:**

- **`TableController`, its builders and `TableEditor`**: `tui-graphs`'
  tabular companions and the candidate unclassified-lines screen (a spec
  Non-Goal, named as a follow-up) are each a new row type and one builder
  chain.
- **`KohleApp.read` / `write`**: every future screen and action gets error
  display, the reader refusal and reload by calling them.
- **`ColumnEditor`**: any future editable field with EU's `execute(id, value)`
  shape is one `.editor(...)` call.
- **`kohle/app/parsing.py`, `texts.py`, `importing.py`**: new CLI commands and
  `cli-output-polish` use them instead of adding inline parsers and strings.
- **`RangeBar` and `FuzzyPicker`**: any view with a typed range or a choice
  among named rows.

### Extension points

| Extension | Seam | Contract |
|---|---|---|
| A new screen (`tui-graphs`, unclassified lines) | one `VIEWS` entry and a `View` subclass | implements `reload()`; reaches the ledger only through `app.read` / `app.write`; gets its tab, number key and palette command from the entry |
| A new table | a builder chain over a new frozen row dataclass, listed in its view's `TABLES` | the builder checks the declaration; the view reads and calls `show(rows)` |
| A new editable column | `TableControllerBuilder.editor(column, ColumnEditorBuilder…)` | the use case is `execute(id, value) -> Result[Edited, E]`, one group per call, a no-op writes nothing and never refuses (EU §2.2) |
| A non-text editable value | `ColumnEditorBuilder.parse` (added then, §3.1) | parsers live in `kohle/app/parsing.py` and return `ParseError` naming the field |
| Adds in the TUI (a later feature) | `TableControllerBuilder.adder` and an `appending` state, re-added then (§3.6) | the add use case's arguments are bound to row fields and checked at build, as the old `RowAdderBuilder` did |
| Another importer frontend or a batch import | `import_statement_file` | the caller loads plugins and passes a session factory; returns the count or the error as a value |
| CLI wording changes (`cli-output-polish`, `cli-command-naming`) | `kohle/app/texts.py` | changing a sentence changes it in both frontends; docs follow |
| Running use cases off the event loop | `KohleApp.read` / `write` | would need an action-in-flight guard so a second key cannot start a second action, and responses dropped for views that changed; nothing else depends on the calls being synchronous |
| Plugins | none in the TUI | importer and price plugins are unchanged |

### Build vs. buy

| Component | Decision | Evaluated, and why not |
|---|---|---|
| TUI framework | **Buy**: Textual 7.5.0, already pinned | – |
| A tree with columns and a cell cursor | **Build** a tree mode on `DataTable` (indentation, collapse set) | Textual's `Tree` has no columns and no cell cursor, so name, IBAN and parent could not be cells. Textual 7.5 has no tree-table widget. |
| Vim keys, `gg` | **Build**: bindings plus a pending-`g` flag | Textual has no key sequences and no vim mode. |
| Fuzzy matching | **Buy**: `textual.fuzzy.Matcher` | – |
| The parent picker | **Build** a `ModalScreen` over `Input` and `OptionList` | Textual's command palette is app-wide, its hits run callbacks rather than return a value, and it cannot stay open showing a refusal. |
| Account name completion | **Buy**: `SuggestFromList` | – |
| Date range entry | **Build**: two `Input`s | The spec builds a calendar only if typed fields prove unfriendly; Textual has none, and a third-party date picker was not evaluated for that reason. |
| File choice | **Build**: a typed path with `~` expansion | Textual's `DirectoryTree` is available if the typed path proves a nuisance (spec). A path-completing suggester is a smaller step and also deferred. |
| Editor state | **Buy**: `python-statemachine`, already a dependency (the Deutsche Bank importer) | – |
| In-place cell editing | **Build**: an absolutely positioned `Input` over the cell | Textual's `DataTable` has no edit mode. |
| Declaration checking | **Build**: the builders, over `dataclasses.fields` | mypy cannot check field names given as strings, and the spec wants `build()` to return its errors. |
| Async tests | **Build** `drive()` over `asyncio.run` | **pytest-asyncio** is a new dependency and a pyproject setting for what a five-line helper does with the existing synchronous fixtures. |
| Visual regression | **None** | **pytest-textual-snapshot**: SVG snapshots break on Textual upgrades and on unrelated layout changes, and the spec's checks are about content and behaviour. |

### Abstractions introduced

| Abstraction | Forcing problem |
|---|---|
| `AccountRow`, `StatementLine`, `Statement` | The spec forbids ORM instances in the table layer; `Statement` keeps the heading current after a rename. |
| `QueryAccountStatement` | The TUI holds an id and dates; the CLI's use case is keyed by name and quotes typed text in its errors (§4). |
| `HoldingRow`, `BudgetLine` | The table needs flat rows; the reports are nested and carry the totals the strips show. |
| `UnknownImporterPlugin` | The shared orchestration returns "Plugin not found" as a value instead of raising a `ClickException`. |
| `import_statement_file` | The spec: the TUI reaches the CLI's sequence without copying it. |
| `ParseError`, `RangeError`, the parsers, `budget_range`, `DEFAULT_MAX_AGE_DAYS` | The spec puts parsing in one module both frontends use; the budget messages must match the CLI's. |
| `texts.py` functions | The TUI must say what the CLI says (§6.3). |
| `TableController[R]` | One typed object per table that the widget is generic over. It holds the row type, key, tree parent, columns, edit bindings, and the session factory edits are built from. The user's decision (§3.6), and the spec's edits declared in the app layer and bound to use-case classes. |
| `TableControllerBuilder`, `EditPolicyBuilder`, `ColumnEditorBuilder` | Field names are strings that mypy cannot check. The builders check them against `R` when the table is built and return every mistake as a value (the spec's `build()` defect). |
| `EditPolicy[R]` | Per column: the header, the render, and whether it is editable. It is what `populate_columns` returns. |
| `ColumnEditor[R, V]`, `EditsById` | One edit's binding: the use-case class, the id field, the value entry and the status text. `EditsById` is typing only: it states EU's contract so mypy checks the four bindings. |
| The build errors, `TableEditorBuildFailed` | The builders return their mistakes as values; the aggregate carries all of them at once. |
| `TableEditor[R]` | Six tables need the same vim keys, filter, cursor persistence and reload behaviour; one needs tree mode; two need editing. |
| `TableEditorStateMachine` | Three modes decide what `enter`, `escape`, `e` and `/` do and whether the shell's keys are live. An in-place editor has no screen stack to hold that. |
| `TableCellEditor`, `FuzzyPicker` | The editor must stay open with the typed text on a refusal; the parent is chosen from names. |
| `RangeBar` | Statement and Budget enter a typed range the same way (focus, apply, escape). |
| `View` with `reload()` | The shell reloads whichever view is shown, uniformly. |
| `VIEWS` | One list gives tabs, number keys and palette commands, so they cannot disagree. |
| `KohleApp.read` / `write` | One place for the session factory, the `Result` opening, the status bar, the reader refusal and the reload. |
| `startup()` | The pilot must run the App a real start builds, without `.run()`. |

**Deliberately not introduced:** a lister on the controller (§3.3);
`RowAdder` (§3.6); a modal text editor (§3.5); `Option` slots in the builders
(§3.2); a `parse` hook with no caller (§3.1); a tree widget separate from the
table; a clock abstraction (tests use `time_machine`); a TUI error hierarchy
beyond the build errors; worker threads; a `Provider` subclass for the
palette; a stylesheet file; row use cases for the reports (§4); a shared
startup function with the CLI (§2.1).

### Alternatives rejected

| Rejected | Why |
|---|---|
| One Textual `Screen` per tab, or App `MODES` | Each screen would recompose the header, status bar and footer and sync the tab bar by hand; the status text would have to be mirrored between screens. A `TabbedContent` in one shell gives the tab bar and switching for free. |
| Global keys on the App | App bindings stay active under modals, so `ctrl+r` typed into the picker would redo. `Shell` bindings are off under a modal and gated by `check_action` under the in-place editor (§2.6, §3.4). |
| Textual's `Tree` for accounts | No columns, no cell cursor (Build vs. buy). |
| Deleting the table editor for `TableSpec` / `Column` / `CellEdit` declarations checked only by a test, with a `ModalScreen` editor and no state machine (this design's first version) | Rejected by the user: "a generic type safe controller for all tables is useful". It also turned declaration mistakes into test failures instead of build-time values, against the spec's fix for `build()` (§3.6). |
| A `ModalScreen` for the text editor | "Editing" would be recorded twice, in the screen stack and in the state machine. The in-place editor's defect was layout, fixed by `position: absolute` (§3.5). |
| A picker anchored at the parent cell | It needs room for a list and flip logic near the bottom; a modal is Textual's idiom for a fuzzy choice (§3.5). |
| A lister on the controller (`populate_rows` calling the list use case) | A view's one read feeds several tables and a strip. Per-table listers would read twice or leak the rest by side effect (§3.3, §12 G15). |
| Keeping `RowAdder` for later | No caller and no test; built on `Record` and a `UnitOfWork` argument (§3.6). |
| Committing inside the state machine's transition (the old `on_submit_edit`) | The transition has already left `editing`, so a refused edit cannot keep the editor open (§3.4). |
| `absorb` stopping at the first error | The spec's fix: `build()` returns the accumulated errors (§3.2). |
| `Option` slots with `unwrap` in `build` | That is the spec's defect. A `None` check that appends an error makes it unrepresentable (§3.2). |
| Read-only unless an editor is bound (no `readonly`) | Keeps the user's explicit policy. A forgotten editor would silently make a column read-only instead of failing the build (§12 G17). |
| `populate_columns` returning a `dict[str, str]` per column | The widget would read headers and editability by string key; a typed `EditPolicy` per column is checked (§12 G18). |
| `ctrl+x` as a plain binding on the cell editor | `Input` binds `ctrl+x` to cut, and the focused widget's bindings win, so it must be a priority binding (§3.5). |
| Name-keyed statement through `QueryJournalByPeriod` | Breaks after a rename; quotes typed text the TUI does not have (§4). |
| Reshaping `QueryJournalByPeriod` to id and dates, resolving and parsing in the CLI | Changes `entries-in-period`'s error text for compact date input (§4). |
| Row use cases for net worth and budget | Reports are not lists; the strips need the totals from the same transaction (§4). |
| The import orchestration as a use case | A use case gets a session, not a factory, and the plugin must run outside the transaction (§6.2). |
| Copying the orchestration into the TUI | Spec. |
| `Select`s for the import accounts | Makes "an unknown account" unreachable; suggestions give most of the convenience (§5.5). |
| An emptied IBAN cell clears it (EU §14's note) | The spec asks for an explicit way; an empty IBAN is refused, as by the CLI, so a mis-typed empty field never silently clears (§3.5). |
| `h` / `l` move columns, tabs on other keys | The spec gives `h` / `l` to the tree and to tab switching (§2.6). |
| Escape at the bottom of the stack quits | The most-pressed key would end the session by accident; `q` and `ctrl+q` quit. |
| Running use cases in worker threads | Adds in-flight and stale-response handling for operations that take milliseconds on a ledger of a few hundred KB; the extension point is recorded. |
| Watching the ledger file | Spec Non-Goal. |
| pytest-asyncio; SVG snapshot tests | Build vs. buy. |
| A calendar picker; a file tree; a path-completing suggester | The spec defers the first two until typed fields prove unfriendly; the third is the smaller step if they do. |
| Sharing the CLI's `_KohleCommand.invoke` logic for startup | §2.1. |
| Catching `TypeError` / `ValueError` from `load_plugins` in the TUI | Would make the TUI and the CLI behave differently for a broken installation, and the PF precedent leaves plugin faults uncaught (§12 G8). |

---

## 11. Slices

Order: **153 → 154 → 155 → 156 → 157 → 158 → 159 → 160 → 161.** 155 and
156 are the spec's slice 3 split in two; both depend only on 153. Every slice
updates `docs/tui.md` (§9), extends the structural guards, and keeps the
oracle (§8.4) byte-identical.

### 153 — The TUI starts and shows the accounts tree

- **Commit 1, deletion only** (§1 Deleted), plus `tui.py` reduced to the
  static welcome so it still imports and the suite stays green.
  `table_controller.py`, `table_edit_policy.py` and `table_editor.py` then
  import a deleted module until the adaptation later in 153.
  `table_editor.py` already fails today, on `DebitCategory`. Nothing imports
  them, and the "every module imports" guard lands with the adaptation.
- **Commit 2**: capture the oracle (§8.4) from the still untouched CLI.
- **Then**: `startup` / `main`; `KohleApp` with `read` / `write` (write unused
  until 157, but the reader refusal is the same function and tested here
  through a test-only call); `Shell` with header, tabs, status bar, footer,
  tab stack, global keys (`1`, `h`/`l`, `r`, `escape`, `:`, `q`); the palette;
  `View` with `TABLES`; `colours.py`.
- **In `widgets/table_editor/`**, the read side, adapted from the user's code
  (§3.6):
  - `TableController` (columns, rendering, tree parent);
  - `TableControllerBuilder` (`for_model`, `tree`, `edit_policy`, `absorb`,
    `build`);
  - `EditPolicy` and `EditPolicyBuilder`;
  - the read-side build errors and `TableEditorBuildFailed`;
  - `TableEditor`'s read side with the `navigation` and `filtering` states:
    cursor, vim keys, tree mode, filter, cursor persistence, the
    `check_action` gating on `Shell` and `KohleApp`.
- **Accounts**: `AccountsView` and `accounts_table` with three read-only
  columns; `AccountRow` and `ListAccount`'s new return type.
- **`VIEWS` holds only Accounts.** Later slices add their entries; the footer
  and palette list only screens that exist.
- **Tests**: `startup` against a ledger one revision behind gives the CLI's
  `LedgerBehind` text on stderr and exit 1 with no App built (compare with
  `kohle-cli list-accounts`'s stderr on the same ledger); `startup().unwrap()`
  on a ledger from `kohle-cli init` shows the Accounts tab with its rows;
  `READER` badge with `ledger.mode = "reader"`; each key; collapse, expand,
  filter with ancestors; palette commands; a read use case monkeypatched to
  return an `Err` shows its text in the status bar, clears the table and the
  App keeps running; visiting the tab and pressing `r` leaves `ListOperations`
  unchanged; while the filter is open, printable keys such as `1` type into
  it, `escape` clears it rather than going back, and `ctrl+p` does nothing; the
  structural guards of §8.3 marked 153; `tests/test_table_controller.py` for
  the read-side builders (§8.2). The scaffolded
  `test_table_specs_name_fields_of_frozen_row_types` becomes the "every table
  builds" guard.
- **Docs**: `docs/tui.md` (start, shell, keys, Accounts, reader, errors);
  nav; `getting-started.md`; `AGENTS.md`; the README bullet (§9).

### 154 — An account's statement over a typed date range

- `StatementLine`, `Statement`, `_period_lines`, `QueryAccountStatement`;
  `QueryJournalByPeriod` returns `StatementLine`; `entries-in-period` reads
  the dataclass. `kohle/app/parsing.py` with `ParseError`, `parse_date`,
  `parse_decimal`, `parse_effective_from`, and the CLI's two param types
  turned into adapters. `RangeBar`; `StatementView`; Accounts `enter`.
- **Tests**: `QueryAccountStatement` returns exactly `QueryJournalByPeriod`'s
  lines for the same account and range, refuses `start >= end` with the same
  error type, and gives `AccountIdNotFound` for a stale id; `enter` opens the
  statement and `escape` returns to Accounts; the TUI's rows equal
  `entries-in-period`'s for the same account and range; `[` / `]` arithmetic
  (pure) and through the keys; an invalid typed date shows `from: '…' is not
  a date YYYY-MM-DD` and queries nothing; a reversed range shows the CLI's
  message; after a CLI rename and `r`, the heading shows the new name.

### 155 — Net worth with a summary strip

- `kohle/app/texts.py` with `market_status`, `estimates_line` and the section
  names, moved from the CLI; `DEFAULT_MAX_AGE_DAYS`; `HoldingRow`,
  `holding_rows`; `NetWorthView`.
- **Tests**: on a scratch ledger with a fresh, a stale and an unpriced
  holding and a non-euro close, the strip's two totals and estimates line
  equal `kohle-cli net-worth`'s lines; flagged cells carry the amber style
  and no other cell has a colour; subtotals match and are hidden on a
  euro-only ledger.

### 156 — Budget over a typed date range

- `RangeError`, `budget_range`, and `budget_cmd` calling it; `budget_note`
  moved to `texts.py`; `BudgetLine`, `budget_lines`; `BudgetView`.
- **Tests**: `budget_range` defaults and both refusals (pure, and the CLI's
  existing budget tests unchanged); the TUI's rows equal `kohle-cli budget`'s
  rows for the default range and an explicit one, including `short` and
  `partial day` notes and a non-monthly recurrence; overshoot cells red; the
  strip's sums (per §12 G5's assumption); an end date after today and a start
  after the end show the CLI's texts.

### 157 — Import a statement

- `kohle/app/importing.py`, `UnknownImporterPlugin`, `parse_path`,
  `import_done_text`, `NO_PLUGINS`; the CLI's `import_statement` and
  `list_importer_plugins` call them; `ImportView`. The first real `write`.
- **Tests**: importing `tests/fixtures/deutsche_bank_statement.csv` through
  the TUI writes the same entries as `kohle-cli import-statement` on a
  snapshot copy of the same ledger (compare `entries-in-period` for each
  account touched), and `ListOperations` gains exactly one group; a broker
  file with an instrument account; each failure — a malformed file (plugin
  error), a missing path (unreadable), an unknown cash account, a statement
  failing validation (a fake plugin returning duplicate references), a
  failure part-way (`post_entry` monkeypatched to raise on the second row) —
  shows its message, leaves every table and the group count unchanged, and
  the App runs on; on a reader the refusal is shown and the fake plugin's
  `import_statement` is never called.

### 158 — Undo, redo and the history screen

- Global `u` and `ctrl+r` on `Shell`; palette Undo and Redo;
  `group_time`, `undo_status`, `reverted_text` moved to `texts.py`;
  `HistoryView` with its own `u`.
- **Tests**: `u` after a CLI write shows `Undid group N: <label>` and the
  current view reloads; `ctrl+r` shows `Redid …`; a refused undo shows the
  `UndoBlocked` text and writes nothing; History lists the groups with the
  CLI's time and undo texts, dims the ones that cannot be undone, and `u`
  undoes the selected group, not the newest; on a reader both keys and
  History's `u` are refused and no `Undo` / `Redo` is constructed.

### 159 — Edit an account's name, IBAN and parent

- `column_editor.py` (`EditsById`, `ColumnEditor`, `ColumnEditorBuilder`).
- `TableControllerBuilder.editor` and its errors: `MissingColumnEditor`,
  `EditorOnReadonlyColumn`, `MultipleColumnEditor`, `NotAnEditUseCase`.
- `TableController.request_edit`.
- `TableEditor`'s edit half: the `editing` state, `e`, `w` / `b`, the cell
  cursor, `TableCellEditor`'s anchoring and its `ctrl+x` priority binding.
- `fuzzy_picker.py`.
- The three account editors, with `readonly` shrinking to `type`; the parent
  column; the edit sentences moved to `texts.py`.
- **Tests**: rename, set IBAN, clear it with `ctrl+x`, move under a parent and
  to the top level, each with its status text and one group; renaming to a
  live name shows `DuplicateAccountName`, the editor stays open with the typed
  text, the TUI runs on, nothing is written; moving under a parent with
  postings shows `MoveAccount`'s `ParentHasPostings` with the picker still
  open; an empty IBAN shows `EmptyIBAN`; a no-op says nothing changed and
  adds no group; Groceris → Groceries, `u` shows Groceris, `ctrl+r` shows
  Groceries; on a reader `e` is refused before an editor opens; no `ctrl+d`
  binding (§8.3); the cell editor sits over the cursor cell after the table
  has scrolled right and down; while it is open, `1` and `r` type into it
  and `ctrl+r` and `ctrl+p` do nothing; `ctrl+x` cuts in the name editor and
  clears only in the IBAN editor; the editor build errors (§8.2).
- **Inherited**: the "text-to-value parsing in one shared module" criterion is
  met by 154's module (§12 G6 for the parse-failure criterion).

### 160 — Edit an entry's description in the statement view

- The statement table's editor on `description` (`SetEntryDescription`, key
  `entry_id`); `readonly` drops `description`, so the row cursor edits it;
  `set_description_text` moved to `texts.py`.
- **Tests**: edit a recorded entry's description, with its status text and
  one group, undoable with `u`; an imported entry is refused with
  `ImportedEntryDescription`'s text and the editor stays open; a no-op says
  nothing changed (including on an imported entry, EU G2); on a reader it is
  refused.

### 161 — Guarantees for the whole feature

- **No CLI regression**: the oracle (§8.4), `pre_feature_baseline.txt`,
  `transfer_baseline.txt` and `undo_baseline.txt` byte-identical; the full
  suite green.
- **Browsing**: visit every tab, press `r` on each, open a statement, step it,
  filter: `ListOperations` unchanged.
- **Crash part-way**: for import, one edit and undo, a service monkeypatched
  to raise after its flush; the ledger and the group count are unchanged and
  the App runs on.
- **Reader**: every write path refused with the `DeviceIsReader` text and no
  `UnitOfWork` constructed (monkeypatch `UnitOfWork.__init__` to record), with
  the completeness guard of §8.3.
- **No exit on a `Result` error**: each read use case of each view
  monkeypatched to return an `Err`; every view shows the text and the App
  runs on.
- **Docs**: the key-coverage guard (§8.3); `docs/tui.md` lists every screen,
  the keys and the reader behaviour; `AGENTS.md` and the README no longer say
  the TUI is unwired.

---

## 12. Gaps in the spec and the issues

None of these is decided silently. Each says what this design assumes until
the user answers.

- **G1. The statement's default range is not specified.** The Statement tab
  needs a range before the user types one. "1 January through today" (the
  budget's) fails on 1 January: `start >= end` is refused. "The month to date"
  fails on the 1st for the same reason. **Assumed: the 30 days ending today**
  (today − 29 to today), so `[` / `]` step by 30 days.
- **G2. A statement row without a side is ambiguous.** The spec lists date,
  description, quantity and unit. Quantities are stored unsigned with a debit
  flag, and `entries-in-period` shows a `side` column (`dr` / `cr`); without
  it money in and money out look the same. **Assumed: a `side` column, as the
  CLI.** The alternative is a signed quantity (debit positive), which changes
  what "quantity" means relative to the CLI.
- **G3. The parent is edited "in the cell", but the accounts screen has no
  parent column.** Screens lists account, type and IBAN; issue 159 says "`e`
  edits the cell: name …, IBAN …, and parent …". **Assumed: a fourth column,
  `parent`, showing the parent's name**, so `e` edits whatever cell the cursor
  is on. The alternative is a dedicated key (`m`, move) on any cell, keeping
  three columns.
- **G4. "Instrument account (broker plugins only)" is not knowable.**
  `StatementImporterPlugin` does not say whether a plugin yields trades;
  `ImportStatement` decides from the rows (`MissingInstrumentAccount`).
  **Assumed: the field is always shown, optional, labelled "trades only"**;
  a broker file imported without it shows `MissingInstrumentAccount`'s text,
  as in the CLI. The alternative adds a flag to the plugin protocol, which
  changes the plugin API (out of this feature's scope).
- **G5. "Total spent against total capped for the range" has no definition.**
  Cap periods may extend beyond the range (they are shown whole), and a cap on
  a parent and one on its child count the child's spending twice. **Assumed:
  the sums of `spent` and `cap` over the cap-period rows shown, excluding the
  Unclassified and uncapped rows**, with the strip labelled "capped". Other
  readings: all expense spending in the range against the caps; or clipping
  periods to the range and counting nested caps once.
- **G6. Issue 159's "a value that does not parse is refused before any use
  case runs" has no reachable case in this feature.** Name, IBAN and
  description are text stored as typed or trimmed by their use cases, and the
  parent comes from a picker. **Assumed: no parse hook on `ColumnEditor`** (a hook
  with no production caller fails the "no unnecessary abstractions" rule); the
  criterion is vacuous for 159 and 160, and the same behaviour is delivered
  and tested on the typed date ranges (154, 156), where a bad value is refused
  before any query with a message naming the field. The alternative is a hook
  exercised only by a test-only column.
- **G7. A one-line status bar cannot show a long refusal.** `UndoBlocked`
  names every blocking group with its label and can run past 200 characters.
  **Assumed: the bar wraps a message longer than the width to at most three
  lines, then returns to one line with the next message.** Alternatives:
  truncate with an ellipsis and show the full text in a toast or on a key.
- **G8. Raised exceptions still end the TUI.** The spec's guarantee covers
  `Result` errors. A plugin that raises (breaking its contract) and a broken
  plugin installation (`load_plugins` raises `TypeError` / `ValueError`) are
  not `Result`s; the CLI shows a traceback for both today, and
  `call_price_plugins` documents not catching a raising plugin. **Assumed:
  unchanged; Textual exits and prints the traceback.** The alternative is to
  make `load_plugins` and the import call return errors as values, which
  changes the CLI's behaviour for those cases too.
- **G9. "Every `DebitCategory` / `debit_categories` reference" includes
  history.** The migrations (`0001_init.py`, `35071ba4871d_…`,
  `605b7c8fd92d_…`, `5bf6211f49e5_…`, `7f3c1d9a2b40_…`) and
  `test_migration_downgrade.py` name the old table because they describe past
  schemas. **Assumed: deletion covers live code only; migrations and their
  tests are untouched.** Also: `SerializationFailed` is deleted with its only
  user, though the spec does not list it; `kohle/core/resultify.py` (no
  callers) and `kohle/core/option.py` (used only by `resultify` once the
  builders stop using it, §3.2) are left, since the spec does not list them.
- **G10. A one-day statement is impossible. Note.** `entries-in-period`
  refuses `start >= end`, so `from` = `to` is refused in the TUI too, by the
  same use-case rule. Changing it would change the CLI. **Assumed: kept.**
- **G11. "Marks the groups that cannot be undone" can only mark what is known
  without trying. Note.** `undoable = false` and already-undone groups are
  known; whether an undo would be blocked by later groups is known only by
  attempting it, and a refused attempt writes nothing and says why. **Assumed:
  those two are dimmed and labelled, as `list-operations` labels them.**
- **G12. "The CLI's validation messages" for the budget range. Note.** The CLI
  prints `Error: Invalid value for '--to': 2027-01-01 is after today`; the
  `Invalid value for '--to': ` framing is click's. **Assumed: the TUI shows
  `to: 2027-01-01 is after today`**, the same message with the field named the
  way the TUI's parse errors name it.
- **G13. Writes from the TUI are labelled with CLI command names. Note.** The
  label is set by the use case (`rename-account Groceris → Groceries`), so the
  History screen and `list-operations` cannot tell a TUI write from a CLI one.
  **Assumed: fine**, as the spec says the TUI calls the same use cases the
  same way.
- **G14. The README roadmap bullet. Note.** It covers the TUI and graphs
  together. **Assumed: it becomes a `tui-graphs` bullet** once this feature
  lands (the roadmap follows `dev/inbox/`), and the feature list mentions the
  TUI. Issue 161 lists the README; 153 can make the change when it removes
  "unwired" from `AGENTS.md`.
- **G15. The controller does not call the list use case; each view reads.**
  The user's `TableController` had a `list_use_case`, and the spec's defect
  list names `populate_rows`, so a reader could expect `populate_rows` to
  read. But a view's one read feeds several tables and a summary: net worth's
  holdings, subtotals and strip come from one `ValuedNetWorth`, and the
  statement's heading and lines from one `QueryAccountStatement`. **Assumed:
  views read through `app.read` and pass rows to `TableEditor.show`, and
  `populate_rows(rows)` only renders** (§3.3). The alternative gives a lister
  to the controllers whose read is a plain list (Accounts, History), while the
  other views push rows. That puts two loading paths in one widget.
- **G16. `widgets/dialog/` and `widgets/tabbed_pane/` are still deleted.**
  They are the user's prototypes too, like the table editor: a `ListDialog`
  modal with add, edit and delete bindings (`ctrl+a`, `ctrl+e`, `ctrl+d`), in
  two near-copies, each with a `DemoApp`. **Assumed: deleted.** The spec
  deletes the `DemoApp`s, add and delete are not TUI actions, nothing else
  uses `ListDialog`, and the shell uses Textual's `TabbedContent` directly.
  The alternative keeps one `ListDialog` without the `DemoApp`s and the add and
  delete bindings, unused until something needs it.
- **G17. A read-only table lists its columns twice.** `readonly` stays
  explicit, as in the user's `EditPolicyBuilder`, and every editable column
  must have an editor. So the net-worth, budget, history and (until 160)
  statement tables pass the same names to `visible` and `readonly`.
  **Assumed: kept explicit**, because a forgotten editor is then a build
  error, not a column that silently cannot be edited. The alternative derives
  `readonly` from the bound editors and drops `MissingColumnEditor` and half of
  `EditorOnReadonlyColumn`.
- **G18. `populate_columns` returns one `EditPolicy` per column, not one dict.
  Note.** The spec names the defect "one dict keyed to the last column instead
  of one dict per column". **Assumed: one typed `EditPolicy[R]` per column**,
  which fixes the defect and lets mypy check what the widget reads. A
  `dict[str, str]` per column is the literal reading.

---

## 13. Implementation notes

Discoveries made while building, recorded so the design matches the code.

- **153: editors adapted early.** `column_editor.py` imported `UnitOfWork`,
  which the layering guard forbids, so `ColumnEditorBuilder`, the editor build
  errors and `TableController.request_edit` were adapted in 153 instead of 159.
  The editing UI (`e`, the in-place editor, the picker) is still 159's.
- **154: quantity format.** The statement shows quantities in full
  (`f"{q.normalize():f}"`, the net-worth precedent in §5.3), not rounded to
  cents as the CLI's tabulate output is. The match-the-CLI test compares
  quantities numerically.
- **154: refused range.** When the use case refuses a typed range (a reversed
  one, say), the table empties, the status shows the error, the typed text stays
  in the fields and the applied range is unchanged. `r` restores the applied
  range and its rows.
- **154: parse results without `unwrap`.** The statement view opens
  `parse_date` results with `and_then` / `map` / `map_err`, so §8.3's `unwrap`
  allow-list is unchanged. A `KohleApp` method that opens parse results would
  be tidier and is a design change, left for the user.
- **155: `HoldingRow` has two extra fields**, `key` (`section/unit`, a unique row
  key, since EUR can appear in both sections) and `price_places` (2 versus 8
  places). Both are internal to the view.
- **155: Quoted-in column.** It shows on every ledger. The CLI hides it unless
  some close is quoted outside euros.
- **155: flag on fresh rows.** It is empty for a fresh close, so the table never
  shows the CLI's "fresh" text.
- **155: table ids.** `TableEditor.__init__` takes no `id`, so
  `NetWorthView.compose` sets `.id` on its two tables before mounting them.
- **156: `BudgetLine.key`.** `TableControllerBuilder.for_model` needs a row key,
  so `BudgetLine` has `key: str`, `"<account>/<period start>"`, with the account
  label for the two summary rows.
- **156: click's wording.** The real message is `Invalid value for --to: ...`,
  without the quotes G12 shows. The tests assert the real output.
- **156: mixed error types.** `Result.and_then` needs one error type, so
  `views/budget.py` has two identity helpers (`_as_refusal`, `_as_optional`) to
  chain `ParseError` and `RangeError`. Widening `and_then`'s error type would
  be tidier and is left for the user.
- **156: refused range.** A range the parser refuses leaves the applied range
  and the table as they were, as the Statement view's parse errors do. A
  use-case failure still clears the table through `KohleApp.read`.
- **157: blank plugin selection** passes `""` to `import_statement_file`, which
  gives the CLI's `Plugin not found`, so no new wording.
- **157: account names match exactly**, as in the CLI. The suggester is
  case-insensitive, but only accepting a suggestion fixes the case.
- **157: blank file path** shows `file: '  ' is not a file path`
  (`parse_path`). The spec says only that empty is refused.
- **157: focus.** A focused `Select` or `Input` consumes `1`-`6`, `h`, `l`,
  `r` and `q`. The guide says to `tab` out or press `escape`.
- **157: plugins load on every reload**, and the tests monkeypatch
  `load_plugins` in the view module.
- **158: footer labels.** `u` and `ctrl+r` are labelled "Undo" and "Redo", both
  `show=True`. History reloads after every undo and keeps the cursor on the same
  group key, not the same row index.
- **159: the `ctrl+x` clear binding sits on `TableEditor`, not
  `TableCellEditor`.** A binding for `ctrl+x` on the Input subclass replaces
  Input's own cut on that widget, so with `check_action` returning False
  nothing was left to cut. `TableEditor` declares the `priority=True` binding,
  and `check_action` enables it only while an editor is open and its column is
  `clearable`. Everywhere else `ctrl+x` still reaches Input's cut.
- **159: no explicit scroll-into-view** before the editor opens, since
  `DataTable.move_cursor` already scrolls.
- **159: order on success.** The write, the reload and then `committed` happen
  while the table is still in `editing`; §3.5's "hides on committed" holds.
- **159: parent column.** G3's fourth `parent` column was built, so anything that
  assumed three account columns changed.
- **160: marking an entry as imported in tests.** `is_imported` tests for a
  digits-colon reference prefix, which the CLI `record` command cannot produce,
  so the tests set `reference = "1:abc"` in the database directly.
- **160: columns.** `readonly(...)` lists the read-only columns, so
  `description` is simply left out of it; §5.2's "read-only until 160" is that
  list.
- **`_widened` in `importing.py`.** `ImportStatement` returns `Result[int, ImportStatementError]`, while `import_statement_file` also returns `UnknownImporterPlugin` and the plugin's error, so its error type is `Exception`. `_widened` is the identity that widens it for mypy, as the budget helpers do; widening `Result.map_err` itself would touch the core module.
