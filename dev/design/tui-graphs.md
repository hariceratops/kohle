# Design: TUI graphs

Spec: `dev/specs/tui-graphs.md` (frozen, committed in `9a63755` on the
`tui-graphs` branch).
Issues: `dev/issues/162`–`167`.

Precedents, cited by short name:

- **TW**: `dev/design/tui-wiring.md`, including its §13 implementation notes
  (the shell, `KohleApp.read` / `write`, the table layer, the shared
  `kohle/app/` modules)
- **BG**: `dev/design/budgeting.md` (the account partition, `net_spent`,
  lot-cost valuation)
- **CS**: `dev/design/configurable-net-worth-sampling.md` (`NetWorthHistory`,
  roles)

Layering per `AGENTS.md` stays `app -> use_cases -> services ->
infrastructure/domain`. Only services touch a `Session`. Functions return
`Result[T, E]`; domain errors are `Exception` subclasses used as values.

**Upstream state this design assumes.**

- The spec is frozen. Its brief `dev/inbox/tui-graphs.md` is already gone.
- Issues 162–167 are not edited here. §12 says which criteria a slice
  inherits.
- Where the spec or the issues are silent or ambiguous, §13 lists the point
  and what this design assumes. Nothing there is decided silently.

**What this design changes in existing code, flagged.** Nothing is deleted.
The user's table layer (`TableController`, its builders, `TableEditor`, the
state machine) is untouched: charts are not tables (§10, Alternatives). These
existing pieces move or widen, each keeping its behaviour:

| Existing piece | Change | Why | Slice |
|---|---|---|---|
| `budget.py`'s `_typed`, `_window`, `_as_optional`, `_as_refusal` | moved into `kohle/app/tui/ranges.py` as `typed_range` | Budget, Spending and the net-worth chart read a typed range the same way: an emptied field means its default, then the CLI's range check. Three copies would drift. | 165 |
| `statement.py`'s `shifted` | moved to `kohle/app/tui/ranges.py` | Spending steps with `[` / `]` exactly as the statement does. A view importing another view's helper couples two screens. | 165 |
| `statement.py`'s `DEFAULT_DAYS` | moved to `kohle/app/parsing.py` | `kohle-cli spending` and the Spending screen default to the same 30 days. `default_range` stays in `statement.py` and imports the constant. | 162 |
| `cli.py`'s `_account_tree_rows` connector code | the label is extracted to `_tree_label(name, depth, has_children)` | `spending` prints a tree in the same style. Output stays byte-identical, and the TW oracle covers `list-accounts`. | 162 |
| `net_worth_history_cmd`'s inline range checks | moved to `parsing.history_range` | The net-worth chart needs the CLI's messages; `budget_range` is the precedent. Pinning tests land before the move. | 166 |
| `RangeBar.show(start, end)` | `start` may be `None`, shown empty; `RangeBar(start_placeholder=...)` | An emptied net-worth `from` means the earliest entry, which the TUI does not know without a second read (§13 G11). | 166 |
| `View` | gains `COMMANDS` (palette entries) | Toggles must be in the palette (spec). §7. | 164 |
| `NetWorthView`, `BudgetView` `compose` | their existing widgets move into a `ContentSwitcher` pane | `v` switches panes. The tables, the strip and their state are the same objects. | 164, 166 |

---

## 1. Summary of the shape

| Concern | Decision | § |
|---|---|---|
| Spending report | New `QuerySpending(session).execute(start, end) -> Result[list[SpendingRow], SpendingError]` in `kohle/use_cases/spending.py`, under the price guard. One read returns the whole tree: every expense row with a line in the range, with its subtree's net spending and its share of its level. The CLI prints the tree; the TUI shows one level of the same rows. | 2 |
| `kohle-cli spending` | An indented tree in `list-accounts`' style, with `account`, `spent` and `share` columns, then one `Net spending …` line. Defaults and refusals come from the new `spending_range` in `parsing.py`. | 2.4 |
| Line-chart library | **None.** The line chart is drawn in house, braille on Rich `Text`. No new dependency, so `pyproject.toml` is unchanged. | 3.4, 11 |
| Character set | Bars use the full block plus the seven eighth blocks (`▏`…`▉`), so a bar's length has 1/8-cell resolution. The cap mark is `│` and a clipped bar ends in `»`. Lines use braille (2×4 dots per cell), with `┤ │ └ ─` for the axes. | 3.2, 3.4 |
| Minimum chart size | 40×10 cells of the chart's own region, for all three charts. Below it the message names the **terminal** size needed, computed from the shortfall. | 3.1 |
| Axis labels | Bars: one line above them. Budget shows `0`, `cap` and `150%`; Spending shows `0` and the largest amount. Line chart: the y-axis has the max, mid and min (2 places) against `┤`; the x-axis has the first and last date under a `└───` rule. | 3.2, 3.4 |
| Shrinking | Bars drop, in order: the axis line, then value labels (`spent / cap`, amount and share), then notes. A row's overshoot amount is never dropped at or above the minimum. Below the minimum they show a message (Budget) or plain rows (Spending). The line chart drops its axis labels, then shows the message below the minimum. | 3.1–3.4 |
| A bar far past its cap | A fixed axis from 0 to 150 % of the cap, with the cap mark at 2/3 of the bar. Overshoot up to +50 % is drawn to scale in red. Beyond that the red segment fills to the end and finishes in a red `»`. The overshoot amount, `+650.00` in red, has its own column and is the last thing a row drops: it shows at every width from the minimum up (G10, resolved by the user). | 4.2 |
| Sample-date key | **`s`** ("samples") cycles all → `mid-month` → `salary` → all. | 6.3 |
| Does `v` persist? | **Yes, for the session.** Leaving and returning shows the same mode, as every other per-view state does (TW §2.5). Nothing is persisted across restarts. | 7.2 |
| Toggle | `v` switches a `ContentSwitcher` between the existing pane and the chart pane. The footer shows `v Chart` or `v Table`, whichever `v` leads to. The palette has a command for each toggle. | 7 |
| Reads | Budget: one `QueryBudget` feeds the table, the chart and the strip. Net worth: the visible pane only (`ValuedNetWorth` or `NetWorthHistory`). Spending: one `QuerySpending` per reload; drilling re-renders rows already read. All of them go through `KohleApp.read`. | 4–6 |
| Concurrency | Unchanged: single-threaded, synchronous on Textual's loop. | 11 |
| Migrations | None. | – |

**New files**

| File | Contents | Slice |
|---|---|---|
| `kohle/use_cases/spending.py` | `SpendingRow`, `spending_accounts`, `spending_rows`, `QuerySpending` | 162 |
| `kohle/app/tui/widgets/charts/__init__.py` | empty, as `widgets/table_editor/` | 163 |
| `kohle/app/tui/widgets/charts/fit.py` | `MIN_SIZE`, `fits`, `too_small_text`, `clip` | 163 |
| `kohle/app/tui/widgets/charts/bar_chart.py` | `BarRow`, `Tick`, `BarLayout`, `bar_layout`, `render_bars`, `render_plain`, `BarChart` | 163 |
| `kohle/app/tui/widgets/charts/line_chart.py` | `LinePoint`, `LineSeries`, `render_lines`, `LineChart` | 166 |
| `kohle/app/tui/ranges.py` | `shifted` (moved), `typed_range` (moved from `budget.py`) | 165 |
| `kohle/app/tui/views/spending.py` | `SpendingView`, `spending_bars`, `below_zero_text`, `spending_strip` | 165 |
| `tests/test_spending.py`, `tests/test_spending_cli.py` | §9 | 162 |
| `tests/test_bar_chart.py` | pure rendering, and a test-only demo `App` for the pilot | 163 |
| `tests/test_tui_budget_chart.py` | §9 | 164 |
| `tests/test_tui_spending.py`, `tests/test_tui_ranges.py` | §9 | 165 |
| `tests/test_line_chart.py`, `tests/test_tui_net_worth_chart.py` | §9 | 166 |
| `tests/test_tui_graphs_guarantees.py` | §9 | 167 |

**Changed:**

- `kohle/domain/domain_errors.py` (`SpendingError`);
- `kohle/app/parsing.py` (`DEFAULT_DAYS`, `spending_range`, `history_range`, `_refusal`);
- `kohle/app/texts.py` (`share_text`, `net_spending_text`, `NO_SPENDING`);
- `kohle/app/cli/cli.py` (`spending_cmd`, `_tree_label`, `net_worth_history_cmd` calling `history_range`);
- `kohle/app/tui/tui.py` (`VIEWS` gains Spending; view palette commands; `Shell.run_view_command`);
- `kohle/app/tui/views/__init__.py` (`COMMANDS`);
- `views/budget.py`, `views/net_worth.py`, `views/statement.py` (imports only);
- `widgets/range_bar.py`;
- `tests/tui_helpers.py` (`chart_text`);
- the guard registries in `tests/test_price_guards.py`, `tests/test_reader.py`, `tests/test_live_rows.py` and `tests/test_tui_structure.py`;
- `tests/test_tui_statement.py` and `tests/test_tui_shell.py` (imports, palette titles);
- the docs: `docs/tui.md`, `docs/reports.md`, `docs/budgeting.md` (one pointer), `docs/demo/tui.tape`, `docs/demo/tui.gif`, `AGENTS.md`, `README.md`.

**The existing patterns this follows.**

- **One user action is one use-case call through `KohleApp.read`**, and a view
  reads once per reload and feeds every widget from that value (TW §3.3, G15).
- **Reports flatten into app-layer rows in the view module**, as pure,
  tested functions: `holding_rows` and `budget_lines` (TW §4). The charts add
  `budget_bars`, `spending_bars` and `history_series`.
- **Pure fold functions beside the use case**, like `period_rows`,
  `uncapped_spent` and `net_spent` in `budgeting.py`, so the arithmetic is
  tested without a ledger.
- **Shared parsing and wording in `kohle/app/`**: `budget_range` is the
  pattern for `spending_range` and `history_range`, and `budget_note` for the
  shared sentences.
- **The CLI as an adapter**: `budget_cmd` turns a `RangeError` into
  `click.BadParameter(err.problem, param_hint=f"--{err.field}")`.
- **Registries that tests iterate**: `VIEWS`, `TABLES`, `_read_argv`,
  `_READ_ARGV` and the TUI read/write sets. The new command, view and use
  cases join them, so the existing guards cover them.
- **Results opened only in the allow-list** (TW §8.3). The new code opens none:
  views chain parse results with `map` / `and_then` / `map_err`, and use-case
  results go through `read`.

---

## 2. The spending report (issue 162)

### 2.1 What a row is

```python
# kohle/use_cases/spending.py
@dataclass(frozen=True, slots=True)
class SpendingRow:
    account_id: int
    name: str
    parent_id: int | None     # the parent *row*; None at the top level
    depth: int
    spent: Decimal            # net spending of the subtree over the range
    share: Decimal | None     # of the positive rows at this level; None when spent < 0 or none is positive
    has_children: bool
```

- **`parent_id` is the row's parent in the report, not the account's.** At the
  top level it is `None`, even for `Unclassified Expense` filed under a
  category, or an expense account under an asset (§2.2). The field name is
  kept because a future spending table would put `TableControllerBuilder`'s
  tree mode on exactly this field (§11, Extension points).
- **Rows come depth first, siblings largest `spent` first, ties by name.** The
  CLI prints them in this order and the TUI's levels inherit it, so "largest
  first" has one definition.
- **`share` is computed here**, not in either frontend. The CLI and the TUI
  must show the same share at each level (spec), so it is a figure, not
  wording. `spent / positive total of the level` holds for `spent >= 0`; it is
  `None` for a row below zero, or when no row at the level is positive.
- **A row exists when its subtree has at least one line dated in the range.**
  An account with no lines in the range has no row, and its figure is zero.
  Since only leaves are posted to, every row with children has at least one
  child row.

### 2.2 Which accounts, and their subtrees

The partition is BG's `budget_accounts(ctx)`, reused unchanged. It holds every
live account by name, the `People` subtree and the `Unclassified Expense`
subtree. On top of it:

- **Excluded everywhere:** the `People` subtree (spec).
- **Top-level rows:**
  - the `Unclassified Expense` account, when it exists (spec: its own
    top-level row);
  - every expense account outside both subtrees that has **no expense-type
    ancestor**.

  The spec says "parent". "Ancestor" gives the same rows on a normal tree, and
  stops an expense account under an asset under an expense category from
  being counted twice (§13 G1).
- **A row's children** are its account's direct children, minus the People
  subtree and minus the `Unclassified Expense` account. The last one only
  matters when it is filed under a category, and removing it keeps it out of
  that category's figure, as `QueryBudget` does with `covers - unclassified`.
- **Children of any type count.** The tree rules allow an asset under an
  expense category. `QueryBudget` counts every descendant of a capped account
  (`descendant_account_ids_service`), so the report does the same, or the
  budget-agreement goal fails on such a tree (§13 G2).

### 2.3 The use case and its pure parts

```python
def spending_accounts(partition: BudgetAccounts) -> frozenset[int]
    """Every account whose lines some row counts."""

def spending_rows(partition: BudgetAccounts, lines: Sequence[JournalLine],
                  start: date, end: date, costs: Mapping[int, Decimal]) -> list[SpendingRow]

class QuerySpending(UnitOfWork[list[SpendingRow], SpendingError]):
    def execute(self, start: date, end: date) -> Result[list[SpendingRow], SpendingError]:
        # budget_accounts -> spending_accounts -> account_lines_service -> line_costs -> spending_rows
```

- **Valuation is BG's, reused rather than copied.** `line_costs(ctx, lines)`
  gives lot costs; each account's figure is `net_spent(lines, start, end,
  costs)`, debits minus credits, at lot cost where there is one. That is the
  exact call `QueryBudget` makes, so the two cannot drift.
- **Children are found in memory** from `partition.accounts`' `parent_id`s,
  with one `children` map. `QueryBudget` calls `descendant_account_ids_service`
  per capped account. The report needs every subtree, so one pass over the
  accounts it already holds avoids N queries.
- **Lines for all time, filtered in Python**, as `QueryBudget` does:
  `account_lines_service` has no date filter, and `line_costs` decides from the
  loaded lines whether a currency replay is needed. A dated service is the
  extension point if this is slow on the Pi (§11).
- **No range check in the use case.** Both frontends check through
  `spending_range` first. A `start` after `end` would select no line and return
  `[]`; it is not reachable, so there is no refusal for it.
- **`SpendingError = AccountError | JournalError | LotError`** in
  `domain_errors.py`, beside `BudgetError`. It equals `BalanceError` today; it
  is its own name because `Result`'s error type is invariant and names what
  this use case can fail with, as `BudgetError` does.
- **Under the price guard.** `kohle/use_cases/spending.py` joins
  `_guarded_sources` and `kohle.use_cases.spending` joins `RECORDING_MODULES`
  in `tests/test_price_guards.py`. It imports only from `budgeting`, `lots`,
  `journal_services` and `accounts`, all already guarded.
- **A new module, not `budgeting.py`.** `budgeting.py` is "spending caps"; the
  report has no caps. It imports `budget_accounts` and `net_spent` from there.

**Agreement with `budget`, by construction.** For a capped account `A` and a
range equal to one of its periods:

- `QueryBudget` computes `net_spent(lines in descendants(A) − unclassified, p.start, p.end, costs)`.
- `spending_rows` computes `net_spent(lines in descendants(A) − unclassified − people, start, end, costs)`.

These are equal because a People account cannot sit under a cappable account
(the People subtree is rooted at `People`). Costs are equal because `line_costs`
maps line id to the cost from the same full currency replay, whichever subset of
lines asked for it. An absent row stands for 0, matching a budget row with
`spent` 0.

### 2.4 `kohle-cli spending [--from] [--to]`

```console
$ kohle-cli spending --from 2026-06-01 --to 2026-06-30
account                 spent  share
--------------------  -------  -------
Food/                  600.00  49.0%
|- Groceries           450.00  75.0%
|- Restaurants         150.00  25.0%
Rent                   600.00  49.0%
Unclassified Expense    24.56  2.0%
Gifts                  -10.00  -
Net spending 1214.56, 2026-06-01 to 2026-06-30
```

(Illustrative; the exact spacing is tabulate's. The checked example in
`docs/reports.md` is the authority.)

- **Form: an indented tree, as `list-accounts` prints one.** It uses the same
  `|- ` connectors, and a `/` suffix on rows that have sub-rows.
  `_tree_label(name, depth, has_children)` is extracted from
  `_account_tree_rows` and used by both commands. That is a pure refactor,
  covered by the TW oracle's `list-accounts` output.
- **Every row at every level.** That is a superset of "every level the TUI can
  drill to": the TUI does not drill into rows below zero (§5.3), and the CLI
  still prints their children.
- **`share`** is `share_text(row.share)` (`f"{share * 100:.1f}%"`), and `None`
  prints `-` through `missingval`. The TUI labels use the same function.
- **The closing line**, `net_spending_text(total, start, end)`, gives the sum of
  the top-level rows (negatives included) and the range actually used. The
  defaults are invisible otherwise, and the TUI's strip shows the same sentence
  (§13 G14).
- **Options**: `click.DateTime(formats=["%Y-%m-%d"])`, as `budget` has, so a
  malformed date gets click's own message. `writes=False`.
- **Defaults and refusals**: `spending_range(start, end, today)` (§8.1). The
  `to` defaults to today and the `from` to `to − 29`, so it is 30 days ending
  `to` (§13 G15). A `to` after today or a `from` after the `to` gives
  `budget`'s messages through `click.BadParameter(err.problem,
  param_hint=f"--{err.field}")`. A one-day range is allowed.
- **No rows**: it prints `No spending in this range` (`texts.NO_SPENDING`) and
  exits 0, as `list-accounts` prints `No accounts`.
- **Registries**: `spending` joins `_read_argv` in `tests/test_reader.py` and
  `_READ_ARGV` in `tests/test_live_rows.py`. Both have equality guards over
  `cli.commands`, which fail until it does.

---

## 3. The chart layer

`kohle/app/tui/widgets/charts/` is a package beside `widgets/table_editor/`.
Its rendering is pure: functions from rows and a size to a list of Rich `Text`
lines. The widgets are thin `Widget` subclasses whose `render()` calls those
functions with `self.size`. Every behaviour that the "never garbled" guarantee
depends on is therefore testable without Textual (§9).

### 3.1 `fit.py`: the minimum size and the too-small message

```python
MIN_SIZE = Size(40, 10)

def fits(region: Size) -> bool
def too_small_text(terminal: Size, region: Size, hint: str) -> Text
def clip(text: Text, width: int) -> Text      # cell-aware, ellipsis
```

- **The minimum is the chart's own region**, the widget's `size`, not the
  terminal's. The overhead above and below a chart differs per screen (strip,
  range bar, totals, a status line that can wrap to three lines). Only the
  region says whether the chart fits.
- **The message names the terminal size that would fit**, computed from the
  shortfall: `terminal + max(0, MIN_SIZE − region)` per dimension. For example:
  `Too small for the chart: make the terminal at least 52x21 (it is 45x18). v
  shows the table.` That is a size the user can act on. A region size would
  leave them guessing at the overhead.
- **`hint`** is `"v shows the table."` on Budget and Net worth, as the spec
  asks, and is not used on Spending, which shows plain rows instead (§3.3).
- **Why 40×10.** The spec suggested it, and both charts are usable there:
  - Bars at 40 columns keep a name column of up to 13 cells and a bar of at
    least 26, or, on a row over its cap, the overshoot amount and a bar of at
    least 10 (§3.2).
  - Lines at 40×10 keep the y labels and a plot of about 27×8 cells, or
    54×32 braille dots.

  On an 80×24 terminal every chart pane has at least 13 rows.
- **Widths are cells**, through `rich.cells.cell_len` and `Text.truncate(…,
  overflow="ellipsis")`, so an account name with wide characters cannot push a
  line past the edge.
- **No `Result` and no exceptions.** Every size from 0×0 up is a valid input
  (§9's property test).

### 3.2 `bar_chart.py`: one bar per row

```python
@dataclass(frozen=True, slots=True)
class BarRow:
    key: str
    name: str
    value: Decimal                 # bar length, in the chart's unit
    label: Text                    # right of the bar; the caller may colour part of it
    mark: Decimal | None = None    # the reference (the cap); the part past it is red
    overshoot: str | None = None   # the amount past the mark; drawn red, never dropped above the minimum
    note: str | None = None
    group: str | None = None       # a heading line before the first row of each group

@dataclass(frozen=True, slots=True)
class Tick:
    at: Decimal
    label: str

def bar_layout(rows, ticks, width) -> BarLayout       # the stage and the column widths
def render_bars(rows, top, ticks, size, cursor, offset) -> list[Text]
def render_plain(rows, size, cursor, offset) -> list[Text]
```

- **The widget is unit-agnostic.** The caller passes `value`, `mark` and the
  axis end `top` in one unit, and the strings. Budget passes shares of each
  cap; Spending passes money (§4, §5).
- **Columns:** name (left, at most 24 cells, truncated with `…`), the bar, the
  label (right-aligned), the overshoot (right-aligned, red), then the note. When
  rows carry groups, each group gets a heading line and the names under it are
  indented two cells. Rows that are not over a mark leave the overshoot column
  blank.
- **Bar glyphs:** `█` for full cells, then one of `▏▎▍▌▋▊▉` for the last
  eighths. Spending's bars all share one scale, so a 1/8-cell step is the
  difference between two close categories.
- **The mark is its own column.** A row with a mark has a `│` in the cell at
  `mark / top × bar width`. Fill to its left is plain; fill to its right is red
  (`colours.ERROR`), on the same scale. Because the mark has its own cell,
  nothing is drawn over it. All of Budget's marks sit at the same column, so
  the marks form one vertical rule down the chart.
- **Past `top`** the bar fills to the end and its last cell is `»`, red if it
  is past a mark. The amount is the row's `overshoot` (§4.2).
- **Values at or below zero draw no bar**, and `top <= 0` draws none, so there
  is no division by zero. The label still shows the figure.
- **Shrinking**, in four stages: the first that leaves a bar of at least 10
  cells wins. The overshoot column is in every stage.

  | Stage | Shows | Needs |
  |---|---|---|
  | 1 | axis line, bars, labels, overshoot, notes | bar ≥ 20 cells (the tick labels fit) |
  | 2 | bars, labels, overshoot, notes | bar ≥ 10 |
  | 3 | bars, overshoot, notes | bar ≥ 10 |
  | 4 | bars, overshoot | whatever is left (below) |

  - **The order is the spec's** ("axis labels first, then bar labels"), with
    the user's rule from G10: the overshoot amount is the last thing dropped,
    so it is kept at every width at or above the minimum. The value labels
    (`spent / cap`, or amount and share) go before the notes. That is the
    user's order: the axis line, then the `spent / cap` text, then the rest.
  - **Stage 4 never drops the overshoot.** The overshoot column is placed
    first at its full width. The name column is then clipped, from
    `max(8, width // 3)` down to no less than 8 cells, and the bar takes what
    is left.
    - At 40 columns, with a two-cell group indent, that leaves the bar at least
      10 cells for an overshoot of up to 18 cells: `+` and any amount below
      10^14 at two places.
    - A longer overshoot would shrink the bar below 10 cells, never the amount.
    - So below the minimum is decided only by `fits` (§3.1), and above it
      every over-cap row shows its whole overshoot amount.
- **Axis line:** each `Tick` label sits at its column. The last one is
  right-aligned to the bar's end, and a label that would overlap the one
  before it is skipped. It takes one row and no extra width.
- **Cursor and scroll.** One row is selected. Its name is shown `reverse` (a
  video attribute, not a colour, as the header's `READER` badge). `j`/`down`,
  `k`/`up`, `gg`/`home` and `G`/`end` move it, and the window scrolls to keep
  it in view, with a selected group's first row bringing its heading along.
  `enter` posts `BarChart.Chosen(key)`. Group headings are not cursor stops.
  - The spec's "rows past the screen's height scroll with `j`/`k`" needs a
    selected row anyway for `enter`, so one cursor serves both.
  - The keys mirror `TableEditor`'s names and `show=False`.
- **`show(rows, top, ticks, empty, cursor_key=None)`** replaces the rows.
  - With no rows, the chart shows `empty` as one line.
  - The cursor goes to `cursor_key` if given and present, else stays on the
    same key, else on the same index, clamped. That is `TableEditor.show`'s
    rule, so `r` does not move it.
- **`BarChart(plain_when_small: bool, hint: str)`.** Below `MIN_SIZE` it renders
  `too_small_text(...)`, or `render_plain` when `plain_when_small` is set:
  name, label, overshoot and note per row, with no bars and no axis. The
  cursor, scrolling and `enter` work the same in both modes.
- **Colour**: the widget's only colour is red: on fill past a mark, on a `»`
  past a mark, and on the overshoot column. The overshoot is red because the
  widget draws it so, which keeps the palette rule in one place. Labels arrive
  as `Text`, and the callers in this feature leave them plain.
- **Focusable** (`can_focus=True`). The view's bindings (`v`, `f`, `escape`)
  are reached through the focus chain, and Textual dispatches nothing to a
  view with nothing focused inside it.

### 3.3 Plain rows (Spending below the minimum)

- `render_plain` writes each row as `name  label  overshoot  note`, clipped to
  the width.
  It never writes bars or an axis line.
- It applies only below `MIN_SIZE`. Above it, Spending shrinks through the
  stages like any bar chart (spec).

### 3.4 `line_chart.py`: lines over dates

```python
@dataclass(frozen=True, slots=True)
class LinePoint:
    on: date
    value: Decimal
    style: str                 # "" | colours.ESTIMATE | "dim"

@dataclass(frozen=True, slots=True)
class LineSeries:
    points: Sequence[LinePoint]   # ascending by date
    style: str                    # the segments' style

def render_lines(series: Sequence[LineSeries], size: Size) -> list[Text]

class LineChart(Widget, can_focus=True):
    def __init__(self, hint: str) -> None
    def show(self, series: Sequence[LineSeries], empty: str) -> None
```

- **Braille, 2×4 dots per cell.** x is the date's ordinal and y the value,
  scaled into the dot grid. Consecutive points are joined by Bresenham lines.
  A cell's glyph is `chr(0x2800 + bits)`, with the standard dot-to-bit map.
- **The x-axis is proportional to time, not to the sample index.** Samples
  fall on the 15th, at month end and on salary day, at irregular gaps, and an
  index axis would bend the slope between them.
- **Scales:**
  - y spans the min and max over all series; a flat history widens to ±1.
  - x spans the first and last date.
  - A single sample sits in the middle column ("a one-sample history shows
    that sample").
- **Cell style, first series wins.** The dots of all series merge into one
  glyph, and the cell takes the style of the earliest series in the list with
  a dot there.
  - Within that series, a point's own style beats the segment style, and
    `ESTIMATE` beats `""`.
  - Net worth passes market first, then cost. So cost shows `dim` only where
    market is not, and a cell holding an estimated market sample is amber.
  - Where the two lines coincide (a cash-only ledger), the market line is what
    shows, and they are the same.
- **Axes:**
  - The y labels are the max at the top row, the mid row when the plot is at
    least 5 rows, and the min at the bottom. They are `f"{v:.2f}"`,
    right-aligned in a label column, then `┤` on labelled rows and `│`
    elsewhere.
  - Under the plot comes a `└───` rule, then the first date at the left and
    the last date right-aligned.
- **Shrinking:** labels stay while the plot keeps at least 20×4 cells after
  the label column and the two bottom rows. Otherwise the whole region is plot.
  Below `MIN_SIZE`: `too_small_text(..., hint)`. There are no bar labels to
  drop.
- **Colour**: only the styles the caller puts on points and series, which for
  Net worth are `ESTIMATE` and `dim` (§6.2). The axes and labels are plain.

**Why build it** (the spec's open choice; Build vs. buy in §11 has the full
table):

- **The palette has no exceptions, and the cell styles prove it.** A plotting
  library emits its own colours, which would have to be switched off and then
  re-added per point (an overlay series for the amber samples). In house, every
  style comes from `colours.py` or is `dim`, and a test asserts exactly that.
- **The narrow-terminal rules are ours either way.** The minimum size, the
  terminal-size message, the label dropping and the `v` hint would all wrap a
  library. The library's part would be only the dot plotting, about 60 lines.
- **The tests stay pure.** `render_lines` is a function of the series and a
  size, so the CLI-equivalence and colour tests need no ANSI parsing.
- **No dependency risk on the Pi.** Nothing to pin, nothing to build on
  armv7, no global plotting state.

---

## 4. Budget bars (issue 164)

### 4.1 Layout and the toggle

```
 Spent 1400.00 of 1100.00 capped, 2026-01-01 to 2026-02-12            (strip, unchanged)
 from [2026-01-01] to [2026-02-12]                                      (RangeBar, unchanged)
            0                         cap          150%
 Food
   2026-01-01 ███████████▍             │               100.00 / 300.00
   2026-02-01 █████████████████████████│█████████████» 950.00 / 300.00 +650.00  day 12 of 28
 Rent
   2026-01-01 ████████████████████████▊│               790.00 / 800.00
 Unclassified Expense 7.00 · (uncapped) 0.00
```

- **`compose`**: the strip, then the `RangeBar`, then a `ContentSwitcher` with:
  - `#budget-table`: the existing `TableEditor`, its `id` set after
    construction (TW §13, 155);
  - `#budget-chart`: a `Vertical` of `BarChart(hint="v shows the table.")` and
    a totals `Static`.
- **One read feeds everything.** `_query` calls `QueryBudget` once, then
  `table.show(budget_lines(...))`, `chart.show(budget_bars(report), ...)` and
  `totals.update(budget_totals(report))`. A failed read clears all four, as the
  table is cleared today. "Exactly the rows the table would show" therefore
  holds by construction, and toggling needs no read.
- **Shared range, strip and keys.** `f`, `tab`, `enter` and `escape` behave as
  today in either mode. After applying or cancelling a range, focus returns to
  `focus_table()`, which focuses the visible widget: the table or the chart.
- **`v`** is two bindings on the view:
  - `Binding("v", "show_chart", "Chart")` and `Binding("v", "show_table",
    "Table")`;
  - `check_action` enables exactly one, so the footer says where `v` goes and
    `refresh_bindings()` follows each switch;
  - switching focuses the newly shown widget.

  The table keeps its cursor, filter and rows while hidden: it is the same
  widget (spec: "`v` returns to the unchanged table").

### 4.2 The rows, and a bar far past its cap

```python
OVERSHOOT_TOP = Decimal("1.5")
TICKS = (Tick(Decimal(0), "0"), Tick(Decimal(1), "cap"), Tick(OVERSHOOT_TOP, "150%"))

def budget_bars(report: BudgetReport) -> list[BarRow]
def budget_totals(report: BudgetReport) -> Text     # "Unclassified Expense 7.00 · (uncapped) 0.00"
```

- **One `BarRow` per `BudgetRow`**, in the report's order, so grouped by
  account:
  - `group` is the account and `name` the period start (ISO);
  - `key` is `BudgetLine.key` (`account/period start`);
  - `value` is `spent / cap` and `mark` is 1, so each period is scaled to its
    own cap and a 50 cap and a 1000 cap compare (spec).
- **Label:** `f"{spent:.2f} / {cap:.2f}"`, plain. **Overshoot:** `f"+{over:.2f}"`
  when `is_over`, else `None`; the widget draws it red. **Note:** `day N of M` on
  the running period (`row.day`), else none. The table's `short` note stays in
  the table (§13 G7).
- **How far past the cap is drawn: a fixed axis from 0 to 150 %, clipped.**
  - The cap mark sits at 2/3 of the bar on every row and every screen, so the
    eye learns one column. Most periods are under their cap, and they get two
    thirds of the bar's resolution.
  - Overshoot up to +50 % is drawn to scale in red past the mark.
  - Beyond +50 % the red fill reaches the end and finishes in `»`. The bar no
    longer says how far, so the overshoot column must: `+650.00` in red,
    whatever the ratio. That is the spec's "the overshoot amount must stay
    readable".
  - As the chart narrows, the axis line goes first, then `spent / cap`, then
    the `day N of M` note. The `+650.00` stays at every width from the minimum
    up (§3.2's stage 4; §13 G10, resolved by the user). Below the minimum the
    too-small message points to `v` and the table.
- **Edge values:**
  - A cap of 0 with spending above 0 is drawn as fully clipped (`value` is
    `OVERSHOOT_TOP` plus one), not divided by zero.
  - A cap of 0 with nothing spent draws no bar.
  - A period that nets below zero (refunds) draws no bar and its label shows
    the negative figure.
- **No cap periods in the range:** `empty = "No cap periods in this range"`,
  with the totals still shown below (§13 G7).
- **Totals as text, not bars** (spec), from the report's `unclassified` and
  `uncapped`, in the CLI's row labels. They are plain, since they have no cap.

---

## 5. The Spending screen (issue 165)

### 5.1 Layout

```
 Net spending 1214.56, 2026-11-09 to 2026-12-08 · all categories           (strip)
 from [2026-11-09] to [2026-12-08]                                           (RangeBar)
                      0                                        600.00
 Food/                ████████████████████████████████████████ 600.00  49.0%
 Rent                 ████████████████████████████████████████ 600.00  49.0%
 Unclassified Expense █▌                                        24.56   2.0%
 Below zero: Gifts -10.00
```

- **`SpendingView(View)`**: the strip `Static`, a `RangeBar`,
  `BarChart(plain_when_small=True)` and the below-zero `Static`. `TABLES = ()`.
- **`VIEWS`** gains `("spending", "Spending", "7", SpendingView)`. That gives
  the tab, the `7` key and the palette command (TW §2.3).

### 5.2 Range

- **The applied range** is `self.range: tuple[date, date] | None`, set at the
  first reload to `spending_range(None, None, today)`'s value, so 30 days
  ending today. It survives leaving and coming back, like Budget's.
- **Typed input:**
  - `typed_range(event.start, event.end, lambda s, e: spending_range(s, e, today))`
    (§8.2). An emptied field means its default, as on Budget.
  - A parse error names the field (`from: '2026-13-01' is not a date
    YYYY-MM-DD`). A range error gives `budget`'s text with the field named
    (`to: 2026-12-09 is after today`).
  - In both cases nothing is queried and the applied range and the chart stay
    as they were (TW §13, 156).
- **`[` / `]`**:
  - `shifted(*applied, forward)` (moved, §8.2), then the same
    `spending_range` check, then the query.
  - `]` from a range ending today is refused with `to: … is after today`, and
    the range stays (§13 G12). Shifting never makes a range that the CLI would
    refuse.
- **The keys match the statement's:** `f` focuses `from`, `tab` moves between
  the fields, `enter` applies and `escape` in a field puts the applied range
  back (TW §5.2).

### 5.3 Rows, levels and drill-down

```python
def spending_bars(level: Sequence[SpendingRow]) -> list[BarRow]
def below_zero_text(level: Sequence[SpendingRow]) -> Text | None   # "Below zero: Gifts -10.00 · Returns -3.20"
def spending_strip(level: Sequence[SpendingRow], start: date, end: date, path: Sequence[str]) -> Text
```

- **One read per reload.** `QuerySpending(start, end)` returns every row of
  the tree, and the view keeps them. The current level is `[r for r in rows if
  r.parent_id == level_id]`. Drilling is a re-render, not a read.
  - All levels come from one transaction, so the children shown after `enter`
    always add up to the bar you pressed, even with a CLI writing alongside.
  - Freshness follows TW §2.5: a reload on show, on `r`, after a write, and
    after a range change.
- **Bars are the rows at or above zero; rows below zero are text** under the
  chart (spec).
  - Zero rows stay bars of zero length, so a category whose refunds exactly
    cancel its spending can still be opened (§13 G3).
  - `value` is `spent`, there is no mark, and `top` is the largest `spent` at
    the level. Ticks are `0` and that amount. All bars share that one money
    scale (spec).
  - `name` carries a `/` suffix when `has_children`, as in the CLI tree. The
    label is `f"{spent:.2f}  {share_text(share)}"`. `key` is `str(account_id)`.
  - Bars are not coloured (spec).
- **The strip**:
  - `net_spending_text(total, start, end)`, with `total` the sum of the
    level's rows, negatives included;
  - then ` · all categories` at the top, or ` · Food › Groceries` when
    drilled.

  At a drilled level that total is the category's own figure (§13 G5).
- **Drill-down:**
  - `enter` (`BarChart.Chosen`) on a row with `has_children` pushes `(id,
    name)` onto `self.path`, shows that level and puts the cursor on its first
    row.
  - On a leaf the status line says `Groceries has no sub-accounts`. It is not
    an error, so it is not red.
  - `escape` is `Binding("escape", "up", "Up", show=False)` on the view. Its
    `check_action` is true only while `self.path` is non-empty.
    - When the path is non-empty, `escape` pops a level and puts the cursor on
      the category it came from.
    - At the top `check_action` returns False and Textual falls through to the
      shell's `escape` (global back). This was checked in Textual 7.5.0's
      `App.run_action`, which returns False for a disabled action, so
      `_check_bindings` tries the next binding.
    - In a range field, `RangeBar`'s own `escape` is nearer and wins.
  - A range change keeps `self.path` (spec).
  - If the drilled category has no rows in the new range, its level shows
    `No spending under Food in this range`, and `escape` still goes up.
- **Rows below zero are not drillable in the TUI.** They are text, not cursor
  stops (spec). The CLI prints their children anyway (§2.4, §13 G4).
- **Empty:** `No spending in this range` at the top level. A level whose rows
  are all below zero shows `No spending above zero in this range` in the bar
  area, with the rows listed below.
- **Below the minimum:** plain rows (§3.3), still with the cursor, `enter`
  and `escape`.

---

## 6. The net-worth line chart (issue 166)

### 6.1 Layout and the toggle

```
 from [ earliest ] to [2026-12-08]
 all samples · first 12000.00 (2024-01-31) · last 15234.10 (2026-12-08) · change +3234.10 · min 11800.00 (2024-03-15) · max 15400.00 (2026-11-30)
 15400.00 ┤                                   ⢀⡠⠔⠒⠉⠉⠒⠢
          │                       ⢀⣀⠤⠔⠒⠊⠉
 13600.00 ┤            ⣀⡠⠤⠒⠊⠉⠁
          │   ⢀⣀⠤⠔⠒⠉
 11800.00 ┤⠔⠊⠁
          └──────────────────────────────────────────────
           2024-01-31                           2026-12-08
```

- **`compose`**: a `ContentSwitcher` with two panes:
  - `#snapshot`: the existing strip, holdings and subtotals, unchanged
    (spec: "The snapshot is unchanged");
  - `#history`: `RangeBar(start_placeholder="earliest")`, the summary
    `Static`, and `LineChart(hint="v shows the table.")`.
- **Reads only the visible pane.** `reload()` runs `ValuedNetWorth` as today
  in snapshot mode, and `NetWorthHistory` in chart mode. Unlike Budget, the
  two panes have different use cases, and the history values every sample
  date, which costs real time on a Pi. So it runs only when the chart is shown,
  on `r`, after a write, on a range change, and on `s`.
- **Bindings on the view**, each gated by `check_action` on the mode:
  - `v` → `show_chart` / `show_table`, as on Budget;
  - `f` (`edit_range`, chart only);
  - `s` (`cycle_role`, chart only).

### 6.2 Data

```python
def history_series(rows: Sequence[HistoryRow]) -> tuple[LineSeries, LineSeries]   # market, cost
def history_summary(rows: Sequence[HistoryRow], role: Role | None) -> Text
```

- **Market**: `LineSeries` of `LinePoint(r.on, r.report.net_worth_at_market,
  ESTIMATE if r.report.estimates.estimated else "")`, with style `""`.
- **Cost**: `LinePoint(r.on, r.report.at_cost.net_worth_at_cost, "dim")`, with
  style `"dim"`. Cost is recorded, never estimated, so no cost point is amber.
- **The values are `kohle-cli net-worth-history`'s**:
  - the same use case, `NetWorthHistory(start, end, DEFAULT_MAX_AGE_DAYS,
    role)`, with the default staleness threshold;
  - the same columns: `at market` is `net_worth_at_market` and `at cost` is
    `at_cost.net_worth_at_cost`.

  `LineChart` keeps the series it was given, so the equivalence test reads the
  plotted points back, not pixels.
- **The summary line** (spec: first, last, change, min, max at market):
  - It starts with the sample selection (`all samples`, `mid-month samples`
    or `salary samples`), so the footer's static `s Samples` label needs no
    state.
  - Then `first V (date)`, `last V (date)`, `change ±V` (`f"{v:+.2f}"`),
    `min V (date)` and `max V (date)`. Ties go to the earliest date.
  - A figure from an estimated sample is amber, and `change` is amber when
    either end is, as everywhere else ("amber for stale or estimated values").
- **Empty.** `NetWorthHistory` always returns the sample dated `to` (CS: it
  appends `end`), so "no samples in the range" cannot happen through it.
  - `LineChart.show([], empty=...)` exists anyway for a failed read, which
    clears the chart and the summary as the tables are cleared.
  - The spec's message, `No net-worth samples in this range`, is the `empty`
    the view passes. It is one argument on a path that already exists, not a
    new branch (§13 G6).

### 6.3 Range and sample dates

- **The applied range** is `self.history: tuple[date | None, date] | None`.
  At the first reload it is `(None, today)`: earliest entry through today, the
  CLI's default.
- **Typed input**: `typed_range(..., lambda s, e: history_range(s, e, today))`.
  - An emptied `from` stays `None` and the field shows its `earliest`
    placeholder. An emptied `to` becomes today.
  - The refusals are the CLI's messages with the field named (`to: … is after
    today`, `from: … is after the last date …`). On a refusal the last applied
    range stays. There is no `[` / `]` (spec).
- **`s` cycles `None → Role.mid_month → Role.salary → None`**, which is `(None,
  *Role)` in the enum's order and so matches the spec's "all / `mid-month` /
  `salary`". Each press is one `NetWorthHistory` read with that `role`, so
  "with each role selected, it plots the rows `--role` gives" holds by
  construction. The sample dated `to` is always there, because the use case
  keeps it.
- **Why `s`**: "samples", the word the guide and `--role`'s help use. It is
  unbound everywhere in the TUI (global `1`–`7`, `h`, `l`, `r`, `u`, `q`, `:`;
  tables `j k g G e w b /`; views `f [ ] v`). The other candidates, `c`
  (cycle) and `m` (mode), describe the mechanism rather than the thing.

---

## 7. Shell, palette and keys

### 7.1 Palette commands for toggles

```python
# views/__init__.py
class View(Vertical):
    COMMANDS: ClassVar[tuple[tuple[str, str, str], ...]] = ()   # (title, help, action)

# tui.py
def get_system_commands(self, screen):
    # screens (VIEWS), then each view's COMMANDS, then Undo, Redo, Refresh, Keys, Quit
def Shell.run_view_command(self, view_id: str, action: str) -> None:
    # show the view, then call its action_<action>()
```

| View | Palette title | Action | Key |
|---|---|---|---|
| Net worth | `Net worth chart` | `show_chart` | `v` |
| Net worth | `Net worth table` | `show_table` | `v` |
| Net worth | `Net worth sample dates` | `cycle_role` (shows the chart first if needed) | `s` |
| Budget | `Budget chart` | `show_chart` | `v` |
| Budget | `Budget table` | `show_table` | `v` |

- **Why a `COMMANDS` declaration and not three hard-coded yields.** The spec
  wants every toggle reachable both by a footer key and through the palette. A
  declaration on the view sits next to the bindings it mirrors, and the
  structural guard (§9) checks the two against each other. Hard-coded yields
  in `tui.py` would be invisible to that check. The commands follow the
  `VIEWS` registry pattern.
- **A palette command shows its view first.** The command runs from any tab,
  so `run_view_command` switches tabs (pushing the back stack, as any switch
  does) and then calls the action. The resulting `TabActivated` reload reads
  the mode just set, so the two cannot disagree.

### 7.2 Mode state

- **`v`'s mode persists for the session.** A bool on each view (`charted`)
  survives screen switches, like the ranges, the role, the drill path, the
  filters and the cursors (TW §2.5). Leaving Net worth on the chart and coming
  back shows the chart. Someone watching the history does not have to press
  `v` again after a look at Budget.
- **It resets on restart.** The TUI persists nothing, and kohle never writes
  `config.toml` (`AGENTS.md`). A remembered mode would need a store that does
  not exist.
- **A bool, not a state machine.** `TableEditorStateMachine` earns its keep
  because inputs inside the table take over keys in some states. Here there
  are two panes, and the mode only gates the view's own bindings through
  `check_action`.

### 7.3 Keys added

| Key | Where | Does |
|---|---|---|
| `7` | global | Spending |
| `v` | Net worth, Budget | chart ↔ table (footer label `Chart` / `Table`) |
| `s` | Net worth chart | cycle sample dates |
| `f` | Net worth chart, Spending | edit the range (as on Statement and Budget) |
| `[` / `]` | Spending | shift the range by its own length |
| `j` `k` `gg` `G` `home` `end` | any chart with bars | move the selected row, scrolling |
| `enter` | Spending | drill into the selected category |
| `escape` | Spending, drilled | up one level (at the top: the global back) |

`Shell.busy` and its gating are unchanged. A chart has no editing or
filtering state, and a focused `RangeBar` input consumes printable keys, as on
Budget today.

---

## 8. Shared modules

### 8.1 `kohle/app/parsing.py`

```python
DEFAULT_DAYS = 30                                        # moved from statement.py

def budget_range(start, end, today) -> Result[tuple[date, date], RangeError]          # unchanged behaviour
def spending_range(start, end, today) -> Result[tuple[date, date], RangeError]        # from: to − (DEFAULT_DAYS − 1)
def history_range(start, end, today) -> Result[tuple[date | None, date], RangeError]  # from: stays None
def _refusal(start: date | None, end: date, today: date) -> RangeError | None         # the two checks, the CLI's text
```

- **Three ranges, one pair of checks.** They differ only in the default
  `from`, and their messages are already identical text in the CLI
  (`budget_cmd` and `net_worth_history_cmd` print the same two sentences). So
  the checks live once in `_refusal` and the order stays `to` first, then
  `from`.
- **`net_worth_history_cmd` becomes an adapter**, like `budget_cmd`. Its
  refusals are not pinned by any oracle today (`net-worth-history` appears in
  the baselines only with valid ranges). So 166's first commit adds two tests
  against the untouched CLI, a `to` after today and a `from` after the `to`,
  asserting the exact output, before the move.

### 8.2 `kohle/app/tui/ranges.py`

```python
def shifted(start: date, end: date, forward: bool) -> tuple[date, date]      # moved from statement.py, unchanged
def typed_range[T](start: str, end: str,
                   check: Callable[[date | None, date | None], Result[T, RangeError]]
                   ) -> Result[T, ParseError | RangeError]
```

- `typed_range` is `budget.py`'s chain: each field trimmed, empty → `None`,
  otherwise `parse_date(field, text)`; then `check`. It carries the
  error-widening identities from TW §13 (156) with it. Budget, Spending and the
  net-worth chart call it, then `.map(self._apply).map_err(self._refused)`, so
  the `unwrap` allow-list is unchanged.
- **The Statement keeps its strict parse.** An empty field is an error there,
  and the use case refuses `start >= end` with its own text (TW §5.2).

### 8.3 `kohle/app/texts.py`

| Function | Used by |
|---|---|
| `share_text(share: Decimal \| None) -> str \| None` (`"49.0%"`) | CLI `share` column, Spending labels |
| `net_spending_text(total, start, end) -> str` (`"Net spending 1214.56, 2026-06-01 to 2026-06-30"`) | CLI closing line, Spending strip |
| `NO_SPENDING = "No spending in this range"` | CLI, Spending empty level |

The chart-only wording (the `day N of M` note, `has no sub-accounts`, `No cap
periods in this range`, the summary line) has no CLI twin and stays in its view
module, as the statement's `NO_ACCOUNT` does.

### 8.4 `kohle/app/tui/widgets/range_bar.py`

- `RangeBar(start_placeholder: str = "YYYY-MM-DD")`.
- `show(start: date | None, end: date)` writes `""` for `None`.
- Existing callers pass dates and no placeholder, so they are unchanged.

---

## 9. Testing

Same harness as TW §8: `drive()` over `asyncio.run`, `time_machine` for
today, the `session_factory` and write-guard fixtures, and CLI side-by-side
through `CliRunner` with the same factory. New helper in `tests/tui_helpers.py`:
`chart_text(app, view_id) -> str`, the plain text of the visible chart's
`render()` at its current size.

**Pure tests (no Textual):**

- `spending_rows` on a hand-built partition and lines:
  - subtree sums, and a refund lowering a category;
  - People excluded;
  - Unclassified Expense top-level, including when filed under a category,
    which does not count it;
  - an expense under an asset under an expense counted once;
  - an asset under an expense category counted;
  - zero-line accounts absent and zero-net rows present;
  - order, `depth`, `has_children`, and `share` (`None` below zero and when
    nothing is positive);
  - a one-day range.
- `spending_range` and `history_range` defaults and both refusals. The
  existing `budget_range` tests stay as they are.
- `shifted` moves to `tests/test_tui_ranges.py` with `typed_range`'s cases:
  empty means default, parse error names the field, range error passed
  through.
- `bar_layout`'s four stages at chosen widths, dropping in the order axis
  line, labels, notes.
- **Overshoot kept, as a property:** for every width from 40 to 120 and rows
  with and without overshoots, including an overshoot of 18 cells, each row
  with an `overshoot` shows its whole text, in red, on its own line of
  `render_bars`' output. The test covers every stage.
- `render_bars`:
  - eighth-block lengths;
  - the mark column;
  - red exactly on fill past a mark;
  - `»` past `top`;
  - `top <= 0` and negative values;
  - groups and indentation;
  - cursor `reverse`;
  - wide-character names clipped by cells.
- `render_lines`:
  - dot mapping and a line between two points;
  - one sample in the middle, and a flat series;
  - first series wins a shared cell;
  - amber exactly on cells holding an estimated market point;
  - `dim` cost;
  - label dropping.
- **Never garbled, as a property:** for every width 0–120 and height 0–40,
  `render_bars`, `render_plain`, `render_lines` and the too-small text raise
  nothing. Every line is at most `width` cells and there are at most `height`
  lines.
- **Palette, as a property:** every styled span in any chart output has a
  style in `{ERROR, ESTIMATE, "dim", "reverse"}`, and bars from
  `spending_bars` carry no `ERROR` at all (they have no mark and no
  overshoot).

**Use case and CLI** (`tests/test_spending.py`, `tests/test_spending_cli.py`):

- **The budget-agreement goal**: for each period of a capped account, a
  `QuerySpending` over that period gives that account's `spent` from
  `QueryBudget`. It is parametrised over a monthly cap, a non-monthly
  recurrence, a cap on a parent with children, and an expense paid in a
  currency unit (lot cost, the 114 fixture pattern).
- The exact `kohle-cli spending` output on a small ledger; the defaults under
  `time_machine`, including `--to` alone; both refusals' exact text; a one-day
  range; `No spending in this range`.
- **Reads only**: `list-operations` is unchanged afterwards, and it works on a
  reader through `_read_argv`.

**TUI** (per slice, §12):

- Budget, Spending and Net worth each against the CLI's rows for the same
  range (Spending at the top level and after `enter`, Net worth for each role).
- `v` round trips leave the table's rows and cursor unchanged.
- Too-small at a pilot size below the minimum through
  `pilot.resize_terminal(...)` (available in Textual 7.5.0), then back.
- Each refusal and each empty message.

**Structural guards** (`tests/test_tui_structure.py`):

- the read set gains `NetWorthHistory` and `QuerySpending`, and the write set
  is unchanged;
- footer keys in the guide gains `7`, `v` and `s`;
- new: each `View.COMMANDS` action is an `action_` method of that view, bound
  to a footer-shown binding of that view. Every `show_chart`, `show_table` and
  `cycle_role` binding has a `COMMANDS` entry;
- the `unwrap` allow-list is unchanged, and its equality assertion proves no
  new site appeared.

**No CLI regression**:

- the existing oracles stay byte-identical: `pre_feature_baseline`,
  `transfer_baseline`, `undo_baseline` and `tui_wiring_baseline`;
- 166's pinning tests cover the two `net-worth-history` refusals.

No new oracle file: the CLI changes are one new command, one extracted
label helper and one moved check, each covered above.

---

## 10. Docs

Following `AGENTS.md`: a slice that changes user-visible behaviour updates its
guide page in the same PR. 167 sweeps and checks.

| Page | Change | Slice |
|---|---|---|
| `docs/reports.md` | A "Spending" section. It covers what a row is, the subtree rule, People and Unclassified, below-zero rows, shares, defaults and refusals, and a checked `console` block that builds its own small ledger and passes explicit `--from` / `--to`. The intro lists `spending`. | 162 |
| `docs/budgeting.md` | One sentence pointing to `spending` for spending without caps | 162 |
| `docs/reference.md` | Nothing to edit: mkdocs-click generates `spending`'s entry. The build is run with `--strict`. | 162 |
| `AGENTS.md` | "`budget` reads no prices …" gains `spending` in `kohle/use_cases/spending.py`, under the same guard | 162 |
| `docs/tui.md` | Budget: the chart, `v`, the 150 % axis and `»`. Keys table: `v`. A "Narrow terminals" section (minimum, terminal-size message, what drops first). | 164 |
| `docs/tui.md` | A "Spending" section (range keys, drill-down, below zero, plain rows when small); keys `7`, `[`, `]` | 165 |
| `docs/tui.md` | Net worth: "Over time" (`v`, `s`, the range, amber and dim, the summary line) | 166 |
| `docs/demo/tui.tape`, `docs/demo/tui.gif` | The tour adds `3 v s v`, `4 v`, `7 enter escape`. The gif is regenerated with `vhs`; the tools are system tools, not Python dependencies. | 167 |
| `README.md` | The TUI bullet mentions the charts. The gif shows above "A taste". The roadmap bullet "Charts in the terminal interface." is removed, since the roadmap follows `dev/inbox/` and this feature has landed. | 167 |
| `AGENTS.md` | The `kohle-tui` sentence mentions the charts | 167 |

Fictional accounts and amounts throughout, as `AGENTS.md` requires.

---

## 11. The decision categories

### State and data lifecycle

- **Nothing is written.** Every load is a read use case with a lazy
  `OperationGroup`, so no group is created. Opening, toggling, drilling,
  cycling, shifting and refreshing leave `list-operations` and every table
  unchanged. 167 tests this on a writer and on a reader.
- **One load is one transaction**, and everything a screen shows at once comes
  from it:
  - Budget's table, chart, strip and totals from one `QueryBudget`;
  - every Spending level from one `QuerySpending`;
  - the net-worth summary and both lines from one `NetWorthHistory`.

  So no two things on a screen can disagree, even with the CLI or cron writing
  alongside.
- **Drill-down is in memory** over the last read's rows, so it is consistent
  by construction (§5.3). A drilled level is as fresh as the last reload, which
  is TW §2.5's rule for every view.
- **TUI state is in memory and disposable**: each view's mode, applied range,
  role, drill path, and each chart's cursor and scroll offset. None of it
  needs to be reversible, replayable or auditable, and none of it is
  persisted.
- **No migration, no new persistent format.**

### Error propagation

| Seam | Representation | Who knows what |
|---|---|---|
| `QuerySpending` → frontends | `Result[list[SpendingRow], SpendingError]` | The CLI raises `ClickException(str(err))`. The TUI goes through `KohleApp.read`: status text, `None`, and the view clears its strip, chart and texts. |
| `NetWorthHistory`, `QueryBudget` → views | unchanged `Result`s through `read` | as above |
| typed text → range | `ParseError` / `RangeError` from `parsing.py`, chained in `typed_range` | shown with the field named. The applied range and the chart are kept, and nothing is queried. |
| range → CLI | `RangeError` → `click.BadParameter(err.problem, param_hint=f"--{err.field}")` | exactly `budget`'s path |
| rows → chart widgets | plain values; the widgets return no `Result` and raise nothing for any size | A widget knows rows, a size and styles, never a ledger or an error. Empty is the caller's `empty` string. |
| a TUI bug (an impossible state in a chart) | not caught | TW §12 G8's stance: bugs are not `Result`s |

- **The charts add no error types.** The reachable odd values (`top <= 0`, a
  cap of 0, negative spending, one sample, a flat series, a size of 0) are
  ordinary inputs with a defined drawing. They are not errors.

### Concurrency and ownership

- **Single-threaded, unchanged** (TW §10). Reads run synchronously on
  Textual's event loop. A `NetWorthHistory` over years of samples on a Pi 3
  freezes the UI while it computes, which is the cost TW already accepted for
  reports. `s` and range changes each pay it again.
- **Ownership:**
  - each view owns its mode, ranges, role, drill path and the rows of its last
    read;
  - each `BarChart` owns its rows, cursor, scroll offset and axis;
  - each `LineChart` owns its series;
  - the render functions own nothing.

  No chart state is shared between views.
- **No global mutable state.** That rules out a plotting library with a
  module-level figure, plotext's model, which would be shared by every caller
  in the process (§11, Build vs. buy).

### Reuse

**Used, not rebuilt:**

- BG's `budget_accounts`, `BudgetAccounts`, `net_spent` and `line_costs`, plus
  `account_lines_service`. The spending figure and the budget's `spent` share
  their arithmetic.
- `NetWorthHistory`, `Role`, `QueryBudget`, `BudgetReport`, `HistoryRow` and
  `DEFAULT_MAX_AGE_DAYS`, unchanged.
- `budget_range`'s pattern and its messages, now `_refusal`. `budget_cmd`'s
  adapter shape for the CLI.
- `KohleApp.read`, `View.reload` / `focus_table`, `VIEWS`, `RangeBar`, the
  shell's back stack and `check_action` gating, and `colours.ERROR` /
  `ESTIMATE`.
- `_account_tree_rows`' tree style, through `_tree_label`.
- Textual's `ContentSwitcher`, `Widget.render`, `can_focus`, `SystemCommand`
  and `Pilot.resize_terminal`. Rich's `Text`, `cell_len` and `truncate`.
- The test fixtures, the oracles, and the registries `_read_argv`,
  `_READ_ARGV` and the TUI read set.

**Considered and not shared:**

- **`TableEditor`'s pending-`g` handling** is about eight lines (a bool, reset
  in `on_key`). `BarChart` repeats it rather than extracting a mixin whose only
  content would be that bool.
- **The table layer itself**: bars are not table cells (Alternatives rejected).

**Introduced for the next piece of work:**

- `widgets/charts/`: `BarChart` for any ranked or capped quantity, `LineChart`
  for any dated series, and `fit.py` for any future chart's minimum size.
- `SpendingRow` already fits the table layer: a frozen dataclass with a key
  and a parent field. A spending table, or a pie follow-up, needs no new use
  case.
- `typed_range`, `shifted`, `spending_range` and `history_range` for any
  later range-driven view or command.
- `View.COMMANDS` for any later per-view toggle.

### Extension points

| Extension | Seam | Contract |
|---|---|---|
| Another bar chart (positions, a later income view) | `BarChart.show(rows, top, ticks, empty)` | rows in one unit with `top`; colour only through `mark` (red past it), `overshoot` (red, kept to the minimum width) or the caller's label `Text` within the palette |
| Another dated chart | `LineChart.show(series, empty)` | ascending dates; styles from `colours.py` or `dim`; the first series wins a shared cell |
| Pie chart (spec Non-Goal, possible follow-up) | `SpendingRow.share` | shares are already computed per level by the use case |
| Chart cursor or tooltip (Non-Goal) | `BarChart`'s selected row | not designed now: a value readout would extend the label, and no seam is reserved |
| A spending table | `TableControllerBuilder.for_model(SpendingRow, key="account_id").tree(parent="parent_id")` | rows are frozen and keyed |
| January theming | `colours.py` | no chart hard-codes a colour; theming swaps the constants, and `dim` / `reverse` are attributes |
| Slow history or spending on the Pi | `KohleApp.read` (TW's worker extension point); a dated `account_lines_service` variant for spending | results stay `Result`s; spending's figures must keep equal to budget's |
| More palette toggles | `View.COMMANDS` | the guard pairs each with a footer binding |
| Plugins | none | importer and price plugins are untouched |

### Build vs. buy

What was checked:

- PyPI's JSON metadata on 2026-12-08;
- the project venv: Textual 7.5.0 and Rich 14.3.1, with neither plotext
  package installed.

An install into a scratch venv to exercise plotext was not permitted in this
session. So plotext's behaviour (styles, global figure, sizing) is from its
documented API, not run here. The decision does not rest on it: building
removes the need.

| Component | Decision | Evaluated, and why not |
|---|---|---|
| Line chart | **Build**: braille plotter on Rich `Text`, about 150 lines with axes | **textual-plotext 1.0.1** (2024-11-30) requires `plotext<6,>=5.2.8` and `textual>=0.86.2`. That is two new packages against the spec's "at most one". It has not been released in two years, and its open lower bound says nothing about Textual 7.5. **plotext 5.3.2** (2024-09-24, `py3-none-any`, no runtime dependencies) fits the dependency rule and draws braille lines. But it keeps its figure in module-global state and returns an ANSI string to parse back into `Text`. It colours by default, so the palette needs its theme off plus an overlay series for the amber samples. The narrow-terminal rules would still be ours. And it pins the last release of a superseded major. **plotext 6.1.0** (2026-09-07) ships compiled `py3-none` platform wheels with `manylinux2014_aarch64`, but none for armv7, so a 32-bit Pi OS would build from the sdist. The 6.x line is three months old and its API is new. **Textual `Sparkline`** has one series, no axes and no per-point style. |
| Bars | **Build** (spec: "the in-house shared widget either way") | Textual's `ProgressBar` and its `Bar` renderable draw one thin bar with no label column, mark or overflow. A `TableEditor` column of rendered bars: see Alternatives rejected. |
| Glyphs | Unicode block elements, braille, box drawing, `»` `…` `›` | All single-cell in Rich's tables. Braille needs a font that has it. SSH clients and the gif's renderer do; a bare Linux VT font may not, and the tables are one `v` away. |
| Pane switching | **Buy**: `ContentSwitcher` (Textual 7.5.0) | – |
| Scrolling | **Build**: a cursor and an offset inside `render` | `ScrollView`'s line API or a `VerticalScroll` around a `Static` would add a second scroll model and still re-render on resize. An offset keeps rendering one pure function. |
| CLI tree | **Reuse**: tabulate plus `_tree_label` | – |
| Resize tests | **Buy**: `Pilot.resize_terminal` | – |

### Abstractions introduced

| Abstraction | Forcing problem |
|---|---|
| `SpendingRow` | The spec: the use case returns row dataclasses for the table and bar layers. A flat list with `parent_id` lets one read serve every drill level and the CLI tree. |
| `QuerySpending` | No report returns spending by account (spec Overview). |
| `spending_accounts`, `spending_rows` | The fold and the tree rules are tested without a ledger, as `period_rows` and `uncapped_spent` are. |
| `SpendingError` | `Result`'s error type is invariant and needs one name for the union, as `BudgetError` has. |
| `spending_range`, `history_range`, `_refusal` | Both frontends share the defaults and the CLI's exact messages. Three ranges share the two checks. |
| `DEFAULT_DAYS` in `parsing.py` | The CLI's `spending` default and the TUI's must be one number. |
| `share_text`, `net_spending_text`, `NO_SPENDING` | Both frontends print them (TW §6.3). |
| `_tree_label` | Two CLI commands print trees in one style. |
| `typed_range`, `shifted` in `tui/ranges.py` | Three views read a typed range the same way, and two step it. |
| `fit.py` (`MIN_SIZE`, `fits`, `too_small_text`, `clip`) | Two widgets share the minimum, the message and cell-safe clipping (issue 166 depends on 163 for exactly this). |
| `BarRow` | The spec's row contract: mark, red segment past it, note. `overshoot` is forced by the spec's "the overshoot amount must stay readable": as its own column it can outlast the other labels (G10). `group` is forced by Budget's "grouped by account" without truncating dates into names. |
| `Tick` | The two bar charts' axes differ: shares of a cap against money. |
| `BarLayout`, `bar_layout` | The four-stage shrink order, with the overshoot kept in every stage, is decided once and tested alone. |
| `BarChart` | The spec's one shared bar widget. |
| `LinePoint`, `LineSeries`, `render_lines`, `LineChart` | The line chart. A per-point style is forced by the amber samples, and a series style by the dimmed cost line. |
| `budget_bars`, `budget_totals`, `spending_bars`, `below_zero_text`, `spending_strip`, `history_series`, `history_summary` | Pure flattening per view, the `holding_rows` / `budget_lines` precedent (TW §4). |
| `View.COMMANDS`, `Shell.run_view_command` | Toggles must be in the palette and checkable against the footer (§7.1). |
| `RangeBar(start_placeholder)`, `show(None, …)` | An emptied net-worth `from` must say what it means (§13 G11). |

**Deliberately not introduced:**

- a plotting dependency;
- a chart base class (the widgets share functions, not behaviour);
- a scale or axis object (`top` and `Tick`s suffice);
- a parameter object for `BarChart.show`;
- a per-level spending use case or per-level reads;
- in-memory role filtering (it would duplicate `NetWorthHistory`'s rule);
- a mode state machine (§7.2);
- a mixin for `gg`;
- `ScrollView`;
- a new CLI oracle file (§9).

### Alternatives rejected

| Rejected | Why |
|---|---|
| textual-plotext; plotext 5.3.2; plotext 6.1.0 | Build vs. buy. |
| Bars as a `TableEditor` column (a `render` returning block text) | A bar's length depends on the width left after the other columns, and `render` gets only the row. The shrink order needs columns hidden by width, and the minimum needs the table replaced by a message. All three are chart concerns that would grow the user's table layer and its builders. |
| A dynamic overshoot axis (scale to the largest ratio on screen) | The cap column would move with the data. The axis would still need clipping for a 1000 % outlier, so it would add a moving reference and keep the clip. |
| A logarithmic overshoot segment | Accurate amounts are in the label anyway. A log segment looks like a linear one and misleads at a glance. |
| An axis from 0 to 200 % | It halves the resolution under the cap, where most periods are. |
| Scaling each over-cap bar to fit (the red part compressed) | Two bars of different overshoot would look alike. The clip with `»` says "off the scale" honestly. |
| Minimum size stated for the terminal | The overhead differs per screen and with a wrapped status line; only the region is reliable (§3.1). |
| A region-size message ("needs 40x10") | It cannot be acted on without knowing the overhead. |
| `QuerySpending(start, end, parent_id)` returning one level | A read per drill. The CLI would loop over levels, and levels read at different times could stop adding up. |
| Spending in `budgeting.py` | That module is about caps; the report reuses its partition and valuation by import. |
| Drill path by names | Names can change under a running TUI (rename from the CLI); ids are stable. The path keeps names only for the strip. |
| Filtering roles in memory from one all-roles read | That would duplicate `NetWorthHistory`'s `role in s.roles or s.on == end` rule, which the spec ties to `--role`. |
| Loading both net-worth panes on every reload | `NetWorthHistory` is the expensive read. Budget does load both, because one `QueryBudget` already feeds both. |
| `v` resetting to the table on each visit | Every other per-view state survives switches (TW §2.5). A reset would surprise and costs a key per visit. |
| Persisting `v`, ranges or role across restarts | kohle never writes `config.toml`, and the TUI has no store. |
| One `v` binding labelled `Chart/table` | The footer can say where `v` leads at no cost, through two bindings and `check_action`. |
| `c` or `m` for the sample cycle | §6.3. |
| An amber summary of estimated samples in the summary line | The spec lists exactly what the line shows. Amber on the estimated figures already flags them. |
| Group names repeated on every budget row, or truncated into the name column | Long account names would push out the dates that tell a group's periods apart. |
| A separate Spending table toggle | Not in the spec. Plain rows cover the small-terminal case. |
| Drilling into below-zero rows in the TUI | The spec lists them as text under the chart. The CLI prints their subtree. |

---

## 12. Slices

Order: **162 → 163 → 164 → 165 → 166 → 167**, the spec's slice order. 163 has
no dependency, so it can land before 162 if that is more convenient. Every
slice:

- keeps the oracles byte-identical;
- updates its guide page (§10);
- extends the structural guards;
- leaves the `unwrap` allow-list as it is.

### 162 — Spending report and `kohle-cli spending`

- **Modules**:
  - new `kohle/use_cases/spending.py`;
  - `kohle/domain/domain_errors.py` (`SpendingError`);
  - `kohle/app/parsing.py` (`DEFAULT_DAYS` moved, `spending_range`,
    `_refusal`, with `budget_range` rebased on it);
  - `kohle/app/texts.py` (`share_text`, `net_spending_text`, `NO_SPENDING`);
  - `kohle/app/cli/cli.py` (`spending_cmd`, `_tree_label` extracted);
  - `kohle/app/tui/views/statement.py` (imports `DEFAULT_DAYS`).
- **Types**: `SpendingRow`, `QuerySpending`, `SpendingError`.
- **Tests**:
  - `tests/test_spending.py`: the pure fold cases of §9, and the
    budget-agreement goal parametrised;
  - `tests/test_spending_cli.py`: exact output, defaults, `--to` alone,
    refusals, one-day range, empty, read-only;
  - `tests/test_parsing.py` (`spending_range`);
  - `tests/test_price_guards.py` (`_guarded_sources`, `RECORDING_MODULES`);
  - `tests/test_reader.py` (`_read_argv`);
  - `tests/test_live_rows.py` (`_READ_ARGV`);
  - the existing `budget_range`, statement and `list-accounts` tests and the
    oracles stay green unchanged.
- **Docs**: `docs/reports.md`, `docs/budgeting.md`, `AGENTS.md`'s price-guard
  sentence.

### 163 — Shared horizontal-bar widget with too-small handling

- **Modules**: new `kohle/app/tui/widgets/charts/__init__.py`, `fit.py`,
  `bar_chart.py`.
- **Types**: `BarRow`, `Tick`, `BarLayout`, `BarChart` (with `Chosen`). The
  functions are `bar_layout`, `render_bars`, `render_plain`, `fits`,
  `too_small_text` and `clip`.
- **Tests**: `tests/test_bar_chart.py`.
  - The pure cases and the three properties: never garbled; red is the
    widget's only colour; at every width from 40 to 120, every row with an
    `overshoot` shows its whole overshoot text in red, in every stage.
  - A test-only `App` composing a `BarChart` with fixed rows, which is the
    issue's "demo screen". It lives in the test, not the package: TW deleted
    the package's `DemoApp`s.
  - Pilot: `j`/`k`/`gg`/`G` move the cursor and scroll; `enter` posts
    `Chosen`.
  - Resizing below 40×10 shows the message with the hint, and with
    `plain_when_small` shows plain rows. Resizing back restores the bars, and
    `app.is_running` holds throughout.
  - Pilot: with a row carrying an overshoot, resizing through widths 120, 80,
    60, 50 and 40 shows the stages dropping the axis line, then the label,
    then the note, and the overshoot text stays on screen at every one.
- **Docs**: none user-visible until 164.

### 164 — Budget bars with the `v` toggle

- **Modules**:
  - `kohle/app/tui/views/budget.py`: `budget_bars`, `budget_totals`,
    `OVERSHOOT_TOP`, `TICKS`, the `ContentSwitcher`, `v` bindings,
    `check_action`, `COMMANDS`, and `focus_table` choosing the visible widget;
  - `kohle/app/tui/views/__init__.py` (`COMMANDS`);
  - `kohle/app/tui/tui.py` (view commands in `get_system_commands`,
    `Shell.run_view_command`).
- **Types**: no new public types beyond 163's.
- **Tests**: `tests/test_tui_budget_chart.py`:
  - one bar per `kohle-cli budget` cap-period row, by group and period start;
  - labels `spent / cap`, and `day N of M` on the running period;
  - red fill exactly on the over-cap rows;
  - a 1000 % row ending in `»` with its `+…` overshoot beside it;
  - the overshoot is pinned at every width from the minimum up. For each width
    from 40 to 120, `render_bars` over `budget_bars` of a report with an
    over-cap row shows that row's `+over` in red. A pilot resize through 120,
    80, 60, 50 and 40 shows it on screen at each width, while `spent / cap`
    and `day N of M` drop in that order;
  - a cap of 0;
  - totals text equal to the CLI's two summary rows;
  - `v` round trip with the table's rows and cursor unchanged;
  - a range applied in chart mode changes both panes;
  - the no-caps message;
  - `QueryBudget.execute` monkeypatched to `Err` clears the chart and totals,
    shows the text, and the TUI runs on;
  - below the minimum the message ends `v shows the table.`;
  - `v` in the footer with the right label per mode;
  - palette `Budget chart` / `Budget table`.

  Also `tests/test_tui_shell.py`'s palette titles, and
  `tests/test_tui_structure.py`'s new `COMMANDS` guard.
- **Docs**: `docs/tui.md` (Budget chart, `v`, "Narrow terminals").

### 165 — Spending screen on tab 7

- **Modules**:
  - new `kohle/app/tui/views/spending.py`;
  - new `kohle/app/tui/ranges.py` (`shifted` moved from `statement.py`,
    `typed_range` moved from `budget.py`), with `statement.py` and `budget.py`
    importing them;
  - `kohle/app/tui/tui.py` (`VIEWS` entry).
- **Types**: `SpendingView`. The functions are `spending_bars`,
  `below_zero_text` and `spending_strip`.
- **Tests**:
  - `tests/test_tui_spending.py`:
    - the default range under `time_machine`;
    - `[`/`]` by 30 days, and `]` past today refused;
    - a bad date, a reversed range and a `to` after today each show the
      CLI's message and keep the last range;
    - rows and amounts at the top level and after `enter` equal the CLI tree's
      levels, by name, `spent` and `share`, parsed from `kohle-cli spending`;
    - largest first and one scale (bar lengths proportional);
    - below-zero text;
    - the strip's total, range and path;
    - `enter` on a leaf says `… has no sub-accounts`;
    - `escape` goes up, then is the global back at the top;
    - a range change keeps the level;
    - the no-spending message;
    - plain rows below the minimum, with `enter` still drilling;
    - 40 categories at height 20 scroll with `j`/`G`/`gg`;
    - works on a reader;
    - `7`, the footer and the palette.
  - `tests/test_tui_ranges.py`: `shifted` moved from
    `tests/test_tui_statement.py` (that import changes) and `typed_range`.
  - `tests/test_tui_structure.py`: the read set gains `QuerySpending`.
  - The Budget and Statement range tests stay green unchanged, which proves
    the moves.
- **Docs**: `docs/tui.md` (Spending; keys `7`, `[`, `]` there).

### 166 — Net-worth line chart with its own range

- **Commit 1**: tests pinning `kohle-cli net-worth-history`'s two refusal
  outputs, against the untouched CLI (§8.1).
- **Modules**:
  - `kohle/app/parsing.py` (`history_range`) and `net_worth_history_cmd`
    calling it;
  - new `kohle/app/tui/widgets/charts/line_chart.py`;
  - `kohle/app/tui/widgets/range_bar.py` (placeholder, `None` start);
  - `kohle/app/tui/views/net_worth.py`: the `ContentSwitcher`,
    `history_series`, `history_summary`, the range and role state, `v` / `f` /
    `s` bindings, `check_action`, `COMMANDS`, and `focus_table` choosing the
    visible pane.
- **Types**: `LinePoint`, `LineSeries`, `LineChart`. The function is
  `render_lines`.
- **Tests**:
  - `tests/test_line_chart.py`: the pure cases and both properties;
  - `tests/test_parsing.py` (`history_range`);
  - `tests/test_tui_net_worth_chart.py`:
    - the plotted points equal `kohle-cli net-worth-history` rows, by date,
      `at market` and `at cost`, for the default range and for each role
      after `s`, `s`, `s`, back to all;
    - the sample dated `to` is present under each role;
    - amber exactly on estimated samples, using the stale and unpriced
      holdings of TW's 155 fixture;
    - cost `dim`;
    - summary values;
    - an emptied `from` and `to` take the defaults;
    - both refusals with the CLI's text, keeping the last range;
    - one sample;
    - `v` round trip with the snapshot's strip and holdings unchanged;
    - below the minimum the message ends `v shows the table.`;
    - palette entries;
    - `NetWorthHistory.execute` monkeypatched to `Err` clears the chart.
  - `tests/test_tui_structure.py`: the read set gains `NetWorthHistory`.
- **Docs**: `docs/tui.md` (Net worth over time; key `s`).
- **Dependency**: none, so the issue's "pinned and installs on the Pi" is
  vacuous. `pyproject.toml` and `uv.lock` are unchanged.

### 167 — Docs, guarantees and the regenerated gif

- **Modules**: none in `kohle/`, unless a guarantee test finds a bug. That fix
  then lands here with its test.
- **Tests**: `tests/test_tui_graphs_guarantees.py`:
  - **Read-only**:
    - on a writer, visit 3, 4 and 7, toggle `v` on 3 and 4, cycle `s` three
      times, drill and go up, shift `[`/`]`, and `r` on each;
    - every table's rows (TW's `_snapshot`) and `list-operations` are
      unchanged;
    - the same on a reader device, through `startup()` with `ledger.mode =
      "reader"`, so the reads run on a `mode=ro` connection.
  - **Too small**: each chart (Budget chart, Spending, Net worth chart) at a
    pilot size below the minimum shows its message or plain rows, recovers on
    resizing back, and the app keeps running.
  - **Every screen survives a `Result` error** (the criterion left open from
    161):
    - parametrised over each view and its read: `ListAccount` (Accounts and
      Import), `QueryAccountStatement`, `ValuedNetWorth`, `NetWorthHistory`,
      `QueryBudget`, `QuerySpending` and `ListOperations`;
    - each `execute` is monkeypatched to return `Result.err(...)`;
    - the status shows the text, the view is emptied, `app.is_running` holds,
      and `r` after removing the patch restores the view.
  - **No regression**: the four oracles, and the existing TUI table tests
    unchanged.
  - **Docs guards**: footer keys in `docs/tui.md`, `COMMANDS` against the
    bindings, and `docs/reports.md`'s console examples (`tests/docs_examples.py`).
- **Docs**:
  - the sweep of `docs/tui.md`, checked against every key and message;
  - `docs/demo/tui.tape` extended and the gif regenerated (`uv run vhs
    docs/demo/tui.tape`; needs `vhs`, `ttyd` and `ffmpeg`). If those tools
    are missing on the implementing machine, the slice says so rather than
    committing a stale gif;
  - `README.md` (bullet, gif placement, roadmap line);
  - `AGENTS.md` (TUI sentence);
  - `mkdocs build --strict` for both sites.

---

## 13. Gaps in the spec and the issues

None of these is decided silently. Each says what this design assumes until
the user answers.

**User answers (2026-12-09).** The user accepted G1–G17 as assumed, except
G10. G10 was changed by the user and is resolved below; the design follows
that resolution (§3.2, §4.2).

- **G1. "An expense account with no expense-type parent" can double count.**
  An expense account under an asset under an expense category has a non-expense
  parent, so it would be top-level and also inside the category's subtree.
  **Assumed: no expense-type *ancestor*.** It is the same set on any tree that
  does not interleave types.
- **G2. Non-expense accounts inside an expense subtree.** The tree rules allow
  them, and `QueryBudget` counts every descendant of a capped account.
  **Assumed: counted, and listed as rows**, so children add up to their parent
  and the budget agreement holds. The alternative, counting only expense
  descendants, would break that goal on such a tree.
- **G3. Rows that net to exactly zero.** The spec separates "above zero"
  (bars) from "below zero" (text). **Assumed:**
  - a row with lines that nets to zero is a zero-length bar with share
    `0.0%`, so a category whose refunds cancel its spending can still be
    opened;
  - an account with no lines in the range has no row.
- **G4. Below-zero categories are not drillable in the TUI**, since they are
  text, not bars. **Assumed: the CLI prints their subtree anyway.** "Every
  level the TUI can drill to" is a minimum, and the CLI printing a superset
  does not contradict it.
- **G5. "The total net spending" in the strip.** **Assumed: the total of the
  level shown**, negatives included. At the top that is all net spending; when
  drilled it is the category's own figure. Shares are of the positive rows at
  that level (spec), so with refunds present the shares do not add up to the
  strip's total. The CLI prints the top-level total.
- **G6. "No net-worth samples in the range" cannot happen.** `NetWorthHistory`
  always returns the sample dated `to`, including on an empty ledger, where it
  returns one 0.00 row as the CLI does. **Assumed: the message is passed as
  `LineChart`'s `empty`** and is reached only in the pure widget test. No
  branch is added in the view.
- **G7. What the budget chart's rows and empty state say.**
  - "Grouped by account" is rendered as one heading line per account, with
    rows labelled by period start.
  - Only the running period carries a note (`day N of M`, spec). `short` and
    `over` stay in the table, and overshoot shows as red fill and `+…`.
  - "No caps" is worded `No cap periods in this range`, because caps whose
    periods do not overlap the range give the same empty chart.
- **G8. A cap of 0.** `set-cap` accepts 0. **Assumed:**
  - any spending above 0 draws a fully clipped red bar with the amount in its
    overshoot column;
  - nothing spent draws no bar.
- **G9. "A message naming the size it needs."** **Assumed: the terminal size**
  that would give the chart its minimum, computed from the shortfall
  (§3.1). The alternative is to name the chart's own 40×10.
- **G10. The overshoot amount when labels are dropped. Resolved by the user.**
  - **What the first version assumed:** between the minimum and the width where
    labels fit (about 40–60 columns on Budget), the labels were all dropped, so
    only the red fill and `»` marked an over-cap row.
  - **Why the user rejected it:** it contradicts the spec's "the overshoot
    amount must stay readable either way".
  - **The user's rule, now the design:**
    - the overshoot amount (`+over`, red) is its own field and column
      (`BarRow.overshoot`);
    - it is the last thing a row drops, and is shown at every width at or above
      the minimum;
    - the other labels drop before it, in order: the axis line, then the
      `spent / cap` text, then the notes.

    §3.2's stages carry this, without adding a fifth stage.
  - **Pinned by** 163's overshoot property and resize pilot, and by 164's
    every-width test over the budget rows.
- **G11. Showing "earliest entry" in the net-worth `from` field.** The TUI
  knows the earliest entry's date only by reading it, and the first sample is
  not that date. **Assumed: an empty field with the placeholder `earliest`.**
  The alternative is a second read, which would also need a new use case.
- **G12. `]` into the future on Spending.** Spending refuses a `to` after
  today, as the CLI does; the Statement has no such rule. **Assumed: `]` past
  today is refused with the CLI's message and the range stays.** The
  alternative clamps to today, which would make a range of a different length.
- **G13. Amber marks cells, not stretches.** **Assumed: only the cell holding
  an estimated market sample is amber**; segments are plain. With dense
  samples that covers most of the line in an estimated period. With sparse
  ones it is a single cell, and the summary line's amber figures help.
- **G14. `kohle-cli spending` prints a closing total line.** The spec asks for
  "the same figures". **Assumed: one closing `Net spending …, <from> to <to>`
  line**, because the defaults are otherwise invisible and it is the Spending
  strip's sentence. Drop it to keep the output a bare table.
- **G15. `--to` alone.** **Assumed: the 30 days ending `--to`**, the TUI's
  rule applied to the typed end. The alternative, 30 days ending today with
  only the end moved, could produce a reversed range.
- **G16. Five palette commands, and `v`'s label changing.** The spec asks only
  that toggles be in the palette. **Assumed: a show-chart and a show-table
  command per toggle**, named after what they show, and the footer label
  naming where `v` leads.
- **G17. Plain rows keep the cursor and drill-down.** Issue 163 says "a caller
  can ask for plain rows instead". **Assumed: the plain mode keeps `j`/`k`,
  `enter` and `escape`**, so Spending stays usable on a very small terminal,
  not just readable.

---

## 14. Implementation notes

Discoveries made while building go here, slice by slice, as in TW §13.

### 162

- **162: fixtures post to leaves only.** A parent account refuses postings, so
  fixtures for "a cap on a parent with children" put the spending on the
  children (`Groceries`, `Bakery` under `Food`).
- **162: Click's refusal text is unquoted.** `click.BadParameter(err.problem,
  param_hint="--to")` prints `Error: Invalid value for --to: <problem>`, with no
  quotes around the option. Tests match that.
- **162: the CLI's today in tests** is pinned by monkeypatching
  `kohle.app.cli.cli.date` with a `date` subclass, as `test_budgeting_cli.py`
  does, not with `time_machine`.
- **162: Unclassified Expense is a top-level row only when that account
  exists.** `spending_rows` takes it from `partition.accounts` by name, so
  before the first import there is no such row. Its own children are rows under
  it.
- **162: `share` is `None`** when `spent < 0`, or when no row at the level is
  positive (so a zero row at an all-zero level also has none). A zero row at a
  level with a positive total has share `0.0%`.


### 163

- **163: stage thresholds on a Budget row.** With a group indent, a
  `2026-02-02` name, `950.00 / 300.00`, `+650.00` and `day 12 of 28`, the stages
  switch at widths 70 (axis line gone below), 60 (value label gone below 59),
  and 44 (note gone below 44). The resize pilot's 120, 80, 60, 50 and 40
  therefore show: axis at 120 and 80; label and note at 60; note only at 50;
  the overshoot alone at 40.
- **163: `fit.wrapped(text, size)` is new.** `too_small_text` is one long
  `Text`; a chart region of 40 cells needs it folded and cut to the height, and
  the "never garbled" property needs that result to respect the size. It lives
  in `fit.py` beside `clip`.
- **163: `Text.truncate(0, overflow="ellipsis")` returns `…`**, one cell wider
  than asked, so `clip` returns an empty `Text` for a width of 0 or less.
- **163: `BarChart(hint, plain_when_small=False)`** takes the hint first, since
  it is required. The widget also exposes `cursor` and `cursor_key`, which the
  views of 164 and 165 will need.
- **163: a bar slightly past its mark can show no red.** The mark owns its own
  cell, so an overshoot that ends inside that cell draws no red cell. The
  overshoot column still carries the amount.
- **163: the repo is not `ruff format`-clean**, and mypy runs from
  `~/.local/bin` rather than the venv, so it needs `--python-executable
  .venv/bin/python`.

### 164

- **164: a chart region is two cells narrower than the terminal.** The tab
  pane pads the view, so tests that resize "through 120, 80, 60, 50 and 40"
  resize the terminal to those widths plus 2 to get a chart region of exactly
  those widths.
- **164: `typed_range` and `shifted` moved in this slice** (§8.2 lists them
  under 165), because the Budget view's range handling is rewritten here.
  `statement.py` and `budget.py` import them from `kohle/app/tui/ranges.py`.
- **164: `Shell.run_view_command` finds the view by id**, not through
  `current_view()`: `_current` changes only when `TabActivated` is handled, so
  right after `show_view` it still names the old tab.
- **164: `BudgetView.charted` is read at `compose`** for the switcher's initial
  pane and by `focus_table`, so the mode survives tab switches without a second
  source of truth.

### 165

- **165: the default range is computed from `DEFAULT_DAYS`, not read from
  `spending_range(None, None, today)`.** Opening that Result in the view would
  add an `unwrap` site outside the allow-list, so `_applied` does what the
  statement's `default_range` does. A test pins it to the CLI's default.
  Typed input and `[` / `]` do go through `spending_range`.
- **165: `[` / `]` share one check with the typed range** through
  `spending_range(...).map(_apply).map_err(say)`. The refused `]` text names
  the stepped end (`to: 2026-07-30 is after today`), not today.
- **165: `BarChart(hint="")`** for Spending, since `plain_when_small` never
  shows the too-small message.
- **165: the palette and shell tests** listed six screens; `test_tui_shell.py`'s
  palette test now lists `Spending` after `History`.
- **165: `docs/tui.md`** also moved `1`-`6` to `1`-`7` in the key table and the
  two input-focus sentences.

### 166

- **166: the pinning tests live in `tests/test_sampling_cli.py`**, beside the
  other `net-worth-history` CLI tests, and passed unchanged before and after
  `history_range` replaced the inline checks.
- **166: `_checked` is generic in the start** (`S: date | None`), so
  `history_range` keeps an open `from` while `budget_range` and
  `spending_range` still return `tuple[date, date]`.
- **166: `v` and `s` read.** Switching panes reloads (the snapshot may be stale
  after an undo made in chart mode), and `s` pressed from the snapshot, which
  only the palette can do, shows the chart and then advances the role in one
  read.
- **166: the palette order** follows `VIEWS`, so the Net worth commands come
  before Budget's; `tests/test_tui_shell.py` lists them.
- **166: the test ledger** has one price (2026-02-14) so the history has a fresh
  sample, stale ones and ones with no price: amber and plain market points both
  occur. `tests/test_tui_net_worth_chart.py` pins today to 2026-04-10.
- **166: `tests/test_line_chart.py`'s never-garbled property** takes about 5 s
  per shape at every size 0-120 by 0-40; `_row` builds runs rather than a span
  per cell to keep it there.

### 167

- **167: Result-error tests already existed for Accounts** (`test_tui_shell.py`), **Budget**,
  **Spending** and the **Net worth chart**. The guarantees file adds the rest: Statement,
  the Net worth snapshot, History and Import (whose read is `ListAccount`, so the
  emptied state is the account suggester).
- **167: the reader case runs through `startup()`** on a file ledger with `ledger.mode =
  "reader"`; the writer case uses the in-memory `session_factory`. A file ledger already
  has `People` and `EUR` from `init`.
- **167: below the minimum the message is folded and cut to the region's height**, so at
  very small sizes it is truncated mid-sentence; the tests match its start only.
- **167: the tour's ledger** gets a `Food` category in the hidden prologue (the sandbox
  has none), so Spending has something to drill into. `docs/tui.md` was already complete
  from 164 to 166; no text changed there. `mkdocs` needs
  `uv run --with-requirements docs/requirements.txt`.
