# TUI graphs

## Overview

`tui-wiring` gave `kohle-tui` read-only views of net worth and the budget as
tables. This feature adds charts, each shaped to its data:

- a line chart of net worth over time, from `NetWorthHistory`;
- horizontal bars of spending against each cap period, showing overshoot;
- horizontal bars of spending by expense category over a typed range, with
  drill-down into sub-categories.

No report returns spending by account today. `QueryBudget` returns only capped
accounts' period rows plus one unclassified total and one uncapped total. So
this feature adds a read-only spending report, with its own CLI command,
before the spending chart is built on it.

The whole feature reads and never writes, so it raises no undo concerns.

This document replaces the brief `dev/inbox/tui-graphs.md`. Delete the brief
when this spec is frozen. `git log` keeps it.

## Decisions (user, 2026-12-06 and 2026-12-08)

- **Chart shapes.**
  - Net worth is a line chart over `NetWorthHistory`.
  - Budget is one horizontal bar per cap period, showing overshoot.
  - Spending is one horizontal bar per account. It was first asked for as a
    pie chart. The user replaced the pie with bars on 2026-12-08.
- **One shared horizontal-bar widget** draws both the budget and the spending
  bars, and handles a terminal that is too small.
- **Keys are vim-style**, as in the rest of the TUI.
- **Colour stays minimal**, with no exceptions for charts:
  - red for overshoot;
  - amber for stale or estimated values;
  - dimming allowed, since it is not a colour;
  - nothing else coloured.
- **Ranges are typed `from` and `to` dates** and never snap to budget or
  payday periods.
- **Budget periods follow each cap's own recurrence**, as the budget table's
  rows do.
- **Placement:**
  - On Net worth and Budget, `v` switches between the existing table and the
    chart.
  - Spending is a new screen on tab `7`.
- **Exact values are read from tables and summary lines**, not from a cursor
  on the chart.

## Requirements

### Throughout

- Everything in `tui-wiring`'s *Throughout* section applies to the new
  views:
  - errors are shown and never end the TUI;
  - reader devices browse normally;
  - a view reloads when shown, after a write, and on `r`;
  - every screen and toggle is reachable by a footer key and through the
    command palette.
- **No writes.** Opening, switching or refreshing any chart leaves
  `list-operations` unchanged.
- **A failed read** shows its message in the status line and empties the
  chart, as the tables do.
- **No data is not an error.** Each of these shows a one-line message where
  the chart would be:
  - no net-worth samples in the range;
  - no caps;
  - no spending in the range.

  A one-sample history shows that sample.
- **Colour:**
  - The part of a budget bar past its cap is red.
  - A net-worth sample where any holding is estimated is amber.
  - The cost line is dimmed.
  - Spending bars are not coloured.
- **Narrow terminals:**
  - A chart shrinks to fit, dropping axis labels first and then bar labels.
  - Below a minimum size, a chart is replaced by a message naming the size it
    needs. The architect sets the size, roughly 40×10. On Net worth and
    Budget the message adds that `v` shows the table.
  - Below the minimum on Spending, the rows are shown as plain text: account,
    amount and share, without bars.
  - Resizing never crashes the TUI or leaves a garbled screen.

### Spending report (new use case and `kohle-cli spending`)

- **What it reports:** net spending per expense account over an inclusive
  date range.
  - Net spending is debits minus credits.
  - Each line is valued the way `budget` values it: at its lot cost when it
    has one, in the base currency.
  - Like `budget`, it reads no prices.
- **A category's figure is the sum of its subtree.**
  - At the top level, a row is an expense account with no expense-type
    parent.
  - Drilling into a category lists its direct children, each with its own
    subtree's figure.
- **People are left out.** Accounts under `People` hold what people owe and
  are not spending.
- **Unclassified Expense is its own top-level row**, so the rows add up to
  all spending.
- **Accounts that net below zero** (refunds over spending in the range)
  aren't drawn as bars. They are listed under the chart with their amounts.
  - Shares are taken of the total of the rows above zero.
- **`kohle-cli spending [--from] [--to]`** prints the same figures at every
  level the TUI can drill to. The architect chooses the output form, for
  example an indented tree like `list-accounts`.
  - Its defaults match the TUI's: the 30 days ending today.
  - It refuses a `to` after today and a `from` after the `to`, using
    `budget`'s messages.
  - A one-day range is allowed.
- **Agrees with `budget`.** For a capped account, over a range equal to one
  of its cap periods, the report's figure equals the budget row's `spent`.

### Shared bar widget

- Draws one labelled horizontal bar per row. A row may also carry:
  - a reference mark (the cap);
  - a segment past the mark, drawn red;
  - a text note.
- Handles the narrow-terminal rules above for both screens that use it.

### Budget bars (`v` on the Budget screen)

- **One bar per cap-period row**, the same rows as the budget table, grouped
  by account.
  - A bar's length is that period's spending as a share of that period's cap.
    Each period is scaled to its own cap, so a 50 cap and a 1000 cap can be
    compared.
  - A mark shows the cap, and the part past it is red.
  - Each bar is labelled with spent and cap.
  - The running period is labelled `day N of M`.
- **The architect decides how a bar far past its cap is drawn.** The
  overshoot amount must stay readable either way.
- **The `Unclassified Expense` and `(uncapped)` totals** appear as text under
  the chart, not as bars.
- **The chart shares the screen's range, strip and range keys.** It shows
  exactly the rows the table would show for that range.

### Spending screen (tab `7`)

- **Range:**
  - A typed `from` and `to` range, starting as the 30 days ending today.
  - It stays as applied when you leave and come back.
  - The range keys match the statement's: `f`, `tab`, `enter`, `escape`.
    `[` and `]` shift the range by its own length.
  - Bad dates and bad ranges show the CLI's messages with the field named,
    and the chart keeps the last applied range.
- **The bars:**
  - One bar per category, largest first. Each is labelled with the amount
    and its share of the total.
  - Bar lengths share one money scale.
  - Rows past the screen's height scroll with `j`/`k`, `gg`/`G`.
- **Below the bars:** the accounts that net below zero, as text.
- **A strip on top** shows the total net spending, the range, and the
  drill-down path.
- **Drill-down:**
  - `enter` on a category with sub-accounts shows those sub-accounts as bars,
    over the same range.
  - `escape` goes back up one level. At the top level, `escape` is the
    global back.
  - `enter` on a leaf says it has no sub-accounts.
  - Changing the range keeps the drill-down level.
- **The figures are `kohle-cli spending`'s** for the same range and level.

### Net-worth line chart (`v` on the Net worth screen)

- **Two lines:** net worth at market and at cost, with cost dimmed.
  - Samples where any holding is estimated are amber.
  - Values are as `kohle-cli net-worth-history` gives them, with the default
    staleness threshold.
- **Range:**
  - The chart has its own typed range. It starts as the CLI's default:
    earliest ledger entry through today.
  - An emptied `from` means the earliest entry, and an emptied `to` means
    today.
  - Range keys are as on Budget, with no `[`/`]` stepping.
  - The CLI's range messages apply.
- **Sample dates:** a key cycles all / `mid-month` / `salary`, matching
  `--role`, starting at all. As in the CLI, the sample dated `to` is always
  shown.
- **A line above the chart** shows the first, last, change, minimum and
  maximum at market over the range.
- **The snapshot is unchanged.** It stays as `tui-wiring` built it, and `v`
  returns to it.

## Goals

- **The spending report is right and agrees with the budget.**
  - Testable: on a scratch ledger, a category's figure in `kohle-cli
    spending` equals the sum of its leaves' net spending. A refund lowers it.
    People and Unclassified Expense are treated as stated above.
  - Testable: for a capped account, over a range equal to one cap period,
    `spending` equals that period's `spent` in `kohle-cli budget`.
- **The charts show the CLI's figures.**
  - Testable: the spending bars at the top level, and after `enter` on a
    category, show the same rows and amounts as `kohle-cli spending` for the
    same range.
  - Testable: the budget chart has one bar per `kohle-cli budget` cap-period
    row. A red segment appears exactly on the over-cap rows.
  - Testable: the net-worth chart plots the rows of `kohle-cli
    net-worth-history` for the same range. With each role selected, it plots
    the rows that `--role` gives.
- **Read-only.** Testable: opening, toggling, drilling and refreshing every
  chart leaves `list-operations` unchanged, including on a reader device.
- **Narrow terminals degrade.** Testable: a Textual pilot run at a size below
  the minimum shows the too-small message on each chart. Resizing back
  restores the chart, and the TUI keeps running.
- **No regressions.** Every existing CLI command gives exactly today's
  output, and the existing TUI tables are unchanged.
- **Docs.**
  - `docs/tui.md` covers the Spending screen, the `v` toggles, the chart keys
    and the too-small behaviour.
  - The reports guide documents `kohle-cli spending` with checked `console`
    examples.
  - The TUI gif is regenerated from `docs/demo/tui.tape`.
  - `AGENTS.md`'s TUI description mentions the charts.

## Non-Goals

- **A pie chart of spending.** Replaced by bars. It may be a later follow-up.
- **Any exception to the red-and-amber palette**, and configurable colours or
  themes. Those wait for the January theming work.
- **A cursor or tooltip on a chart** to read exact values. A possible
  follow-up.
- **Exporting charts** as images or files, and zooming or panning.
- **Charts of positions or realised gains**, and any chart beyond the three
  here.
- **Snapping ranges** to budget or payday periods, and stepping the
  net-worth or budget range.
- **Editing caps, sampling rules or classification** from a chart.
- **Income charts**, or spending broken down by anything other than the
  expense account tree.

## Technical Approach

- **Stack:**
  - Python 3.12, Textual pinned at 7.5.0, and the layering and `Result`
    values in `AGENTS.md`.
  - No migration.
  - Each chart load is one read use-case call through `KohleApp.read`.
- **Dependencies:**
  - At most one new pinned dependency is allowed, for the line chart. It must
    install and run over SSH on the Pi, so it must be pure Python or ship an
    aarch64 wheel.
  - The architect chooses between that and drawing with Textual alone.
  - Bars are the in-house shared widget either way.
  - What was found on 2026-12-08: `textual-plotext` 1.0.1 (last released Nov
    2024) requires `plotext` older than 6. `plotext` 5.3.2 is pure Python and
    draws lines and bars. `plotext` 6.1.0 ships compiled wheels, including
    aarch64. Textual itself has only `Sparkline`.
- **The spending use case:**
  - It reuses the budget's lot-cost valuation (`line_costs`, `net_spent`) and
    its account partition (`budget_accounts`: the People and Unclassified
    subtrees).
  - It must read no prices. It sits under the price guard as
    `kohle/use_cases/budgeting.py` does.
  - It returns row dataclasses for the table and bar layers.
- **Existing inputs:**
  - `NetWorthHistory(start, end, max_age_days, role)` returns `HistoryRow`s
    holding a `ValuedNetWorthReport`.
  - `QueryBudget(start, end, today)` returns `BudgetRow`s, each with
    `period`, `spent`, `over`, `is_over` and `day`.
  - Range parsing and messages live in `kohle/app/parsing.py`
    (`budget_range`).
- **Places this touches:**
  - `kohle/use_cases/` (the spending report);
  - `kohle/app/cli/cli.py` (`spending`);
  - `kohle/app/tui/` (bar widget, line chart, budget and net-worth toggles,
    Spending view, tab `7`);
  - `docs/tui.md`, the reports guide, the generated command reference, and
    `docs/demo/tui.tape`;
  - `AGENTS.md`;
  - `pyproject.toml`, if a dependency is chosen.
- **Slice order** (this is also the effort estimate). Each slice stands
  alone:
  1. The spending report use case, plus `kohle-cli spending`.
  2. The shared horizontal-bar widget, with the too-small handling.
  3. Budget bars, with the `v` toggle.
  4. The Spending screen on tab `7`, with typed range and drill-down.
  5. The net-worth line chart, with its own range and the sample-date cycle
     key.
  6. Docs, guarantee tests, and the regenerated gif.

### Left to the architect

- Which library draws the line chart, if any, within the dependency rule
  above.
- Character set (block elements or braille), minimum chart sizes, and how
  axes are labelled.
- The key that cycles sample dates, and whether `v`'s state persists across
  screen switches.
- How a bar far past its cap is drawn.
- `kohle-cli spending`'s output form.

## Open Questions

None. The interview's questions were all answered on 2026-12-08.

## Resolved Questions (user, 2026-12-08)

- **New dependency:** allowed as stated above. The architect chooses.
- **Placement:** `v` toggles on Net worth and Budget. Spending gets its own
  screen on tab `7`.
- **Net-worth chart:**
  - market and cost lines, cost dimmed;
  - range defaults to the CLI's, with no stepping;
  - a key cycles all / `mid-month` / `salary`.
- **Budget bars:**
  - one horizontal bar per cap period, scaled to its own cap, past-cap part
    red;
  - Unclassified and uncapped totals as text.
- **Spending:**
  - a new report plus `kohle-cli spending`;
  - top-level categories with `enter` drill-down;
  - People excluded, Unclassified Expense as its own row;
  - net-negative accounts listed under the chart;
  - 30 days ending today, with `[`/`]` stepping.
  - Changed from the proposal: horizontal bars on the shared bar widget
    instead of a pie.
- **Pie colours:** the question fell away with the pie. There is no colour
  exception.
- **Reading exact values:** fixed charts with a summary line. Tables stay one
  `v` away. No chart cursor.
- **Narrow terminals:** shrink to fit, then a too-small message.
  - On Net worth and Budget, the message points to `v`.
  - On Spending, the rows are shown as plain text.
- **Out of scope:** confirmed as listed under Non-Goals, with the pie added.
