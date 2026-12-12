# TUI panes layout

## Overview

`kohle-tui` shows its screens as tabs: Accounts, Net worth, Spending, Budget
and History. The Statement is a hidden tab that `enter` opens on an account,
and Import is a dialog on `i`. A footer lists the keys of the current screen.
That shell comes from the `tui-ux-findings` work on branch `tui-shell-ux`,
and this feature builds on it.

This feature changes three things:

- **No tab bar.** Each view fills the screen, and you choose it from the
  command palette.
- **Panes only where the brief asks for them.** Accounts becomes two panes:
  the accounts on the left, and on the right the highlighted account's lines,
  following the cursor. That replaces opening a Statement with `enter`.
- **No footer.** A help key shows the keymap instead.

Every typed date range also gets a popup calendar.

Like the shell it replaces, the feature only browses and lays out. Every write
it allows already exists today and stays one use-case call through
`KohleApp.write`.

Source: the brief `dev/inbox/tui-panes-layout.md` and its sketch
`dev/inbox/tui-layout-sketch.png`. Freezing this spec does not delete the
brief. The user decides what happens to it.

**Revised 2026-12-12:** picking a date now applies a valid range at once, a
refused range keeps the last good one and marks the field red, and the
calendar dims and blocks the days each view refuses (was: picking does not
apply, any date can be picked).

## Decisions (user, in the brief)

- The command palette is how you move between views.
- A popup calendar picks dates, because typing a date is inconvenient.
- A help key shows the keymap. The footer key hints go.
- `h` / `l` move between panes, and `j` / `k` move within a pane.
- **Accounts:**
  - The left pane lists the accounts, one per line with the IBAN, indented by
    parent.
  - The right pane has a `from` / `to` header above the highlighted account's
    lines, and it follows the cursor.
  - `enter` no longer opens a statement.
- **Net worth** is full-screen with no pane. `v` (and `s` on the chart) work
  as today. A pane for inspecting one unit or account is a possible later
  addition.
- **Spending** keeps the bar view it has today. The label, bar and percentage
  in the sketch are parts of that one view, not panes. It gains the date
  picker in its header.
- **Budget and History** are full-screen, with no panes.
- An 80-column terminal is not a target. Fitting it is good to have.

Decided by the user after the first draft:

- Choosing a date in the calendar applies the range when it is valid, with
  no second `enter`.
- A range the view refuses queries nothing. The view keeps the last good
  range, the field is red, and the status line gives the view's own message.
- The calendar dims the days the view would refuse, and choosing one does
  nothing but say why.

## Assumptions (the user can flip any of these at freeze)

- **A1. The digit keys stay.** `1` to `5` still show Accounts, Net worth,
  Spending, Budget and History, alongside the palette. This was the brief's
  leaning.
- **A2. Typed dates stay.** The date fields still accept typing, beside the
  calendar. This was the brief's leaning, and it is the only way to type an
  emptied field, such as Net worth's `earliest`.
- **A3. `down` on a focused date field opens the calendar.** The brief
  leaned towards a key on the field. `down` types nothing into a field and no
  key binding uses it while a field has focus, so it clashes with nothing.
  Focusing a field does not open the calendar by itself, so `tab` still walks
  through the fields.
- **A4. `enter` collapses and expands in the Accounts tree.** `h` / `l` now
  move between panes, so `enter` on a parent account toggles it collapsed or
  expanded. `enter` on a leaf does nothing. `h` no longer moves from a child
  to its parent.
- **A5. The left pane shows the account and IBAN only, and `m` moves an
  account.** The sketch shows those two columns. The `type` column goes, and
  so does the `parent` column, because indentation shows the parent. `m` on
  the highlighted account opens the parent picker that `e` on the `parent`
  cell opens today. The alternative is to keep the `parent` column and its
  `e` edit.
- **A6. Left and right arrows mirror `h` / `l`,** as they mirror each other
  everywhere else in the TUI today.
- **A7. The header names the current view.** With no tab bar, nothing else
  says where you are.
- **A8. `?` is the help key.** It is unbound today.

## Requirements

### Throughout

- Everything in `tui-wiring`'s and `tui-graphs`' *Throughout* sections still
  holds, with one exception: the footer is gone (see *Help*). The rest:
  - errors are shown and never end the TUI;
  - a view reloads when shown, after a write, and on `r`;
  - reader devices browse normally and every write is refused before it runs;
  - the TUI never opens a `UnitOfWork`, and reads and writes go only through
    `KohleApp.read` and `KohleApp.write`.
- **Palette:** red, amber, dim and reverse only. Nothing in this feature adds
  a colour.
- **No new dependency.** Everything is built with Textual 7.5.0 alone,
  including the calendar.
- **No writes from browsing.** Moving the cursor, switching views or panes,
  and opening or using the calendar or help leave `list-operations`
  unchanged, on a writer device and on a reader device.
- **Narrow terminals.** At 80×24 every view still shows, Accounts shows both
  panes, and nothing crashes. Content may be truncated. Resizing never
  crashes or garbles the screen.

### Shell

- **No tab bar.** One view fills the space between the header and the status
  line.
- **The header** shows `kohle`, the current view's name, the ledger path, and
  the `READER` badge on a reader device (A7).
- **No footer.** The status line stays as it is.
- **Choosing a view:**
  - The palette (`:` or `ctrl+p`) offers Accounts, Net worth, Spending,
    Budget and History.
  - Fuzzy matching applies, so typing `networth` offers Net worth.
  - The palette offers no Statement view.
  - `1` to `5` show the same five views (A1).
- **Back:** `escape` still returns to the previous view, and does nothing on
  the first. On Spending, `escape` still goes up one level before it goes
  back.
- **What stays:**
  - `i` and the palette's `Import statement` open the Import dialog;
  - `r`, `u`, `ctrl+r` and `q` keep their meaning;
  - while an input, filter, picker, calendar or the help is open, none of
    them act.
- **`h` / `l` no longer switch views.** In a view without panes they do only
  what that view's widget does with them, which is nothing on most views.
- **No standalone Statement view.** Its content lives in the Accounts right
  pane.

### Accounts (two panes)

- **The left pane** is the accounts tree.
  - The columns are the account name, indented by parent, and the IBAN, with
    `-` for none (A5).
  - `j` / `k`, `gg` / `G`, `/` filter, and `w` / `b` between the two columns
    work as in today's table.
  - `e` edits the name or the IBAN, as today.
  - `m` opens the parent picker for the highlighted account (A5).
  - `enter` toggles collapse on a parent account (A4).
  - Collapsed accounts and the cursor survive a refresh, as today.
- **The right pane** has three parts:
  - a heading naming the highlighted account;
  - the `from` / `to` range header;
  - the table of that account's lines, with the same columns, signs and edits
    as today's Statement.
- **The right pane follows the cursor.**
  - Once the cursor in the left pane stops, the right pane shows the
    highlighted account's lines over the applied range.
  - It never stays on an account other than the highlighted one once input
    has stopped, however fast `j` / `k` were pressed.
  - Each load is one `QueryAccountStatement` read through `KohleApp.read`.
- **No highlighted account:** with an empty ledger, or a filter that matches
  nothing, the right pane shows a message instead of a heading and its table
  is empty. This is not an error.
- **A parent account** shows its name and an empty table. Only leaf accounts
  carry lines, so this is not an error.
- **The range** is the Statement's, unchanged:
  - it starts as the 30 days ending today;
  - it stays as applied when the cursor moves to another account, and when
    you leave Accounts and come back;
  - `f` focuses `from`, and `[` / `]` shift the range by its own length;
  - the refusals and their messages are the Statement's, but a refused range
    now keeps the last good range and its lines, as *Calendar* describes,
    where today's Statement empties its table;
  - `f`, `[` and `]` work from either pane.
- **Panes:**
  - Accounts opens with the left pane focused.
  - `l` focuses the right pane's table, and `h` focuses the left pane (A6
    adds the arrows).
  - `tab` / `shift+tab` reach the range fields and the right table, as on
    today's Statement.
  - While a pane's table has an input, picker or filter open, `h` and `l`
    type into it and do not change pane.
- **Focus is visible.** The left pane still shows which account is
  highlighted while the right pane has focus. The two panes are told apart
  without colour, for example with reverse for the focused cursor and dim for
  the other one.
- **After a write** (an account edit, a description edit, undo or redo), both
  panes reload, and the right pane still shows the highlighted account.
- **A failed read in the right pane** shows its message in the status line
  and empties the right pane. The left pane keeps its rows.

### Calendar (date picker)

- **Where it is:** every `from` / `to` range field:
  - the Accounts right pane;
  - Spending;
  - Budget;
  - the Net worth chart.
- **Opening:** `down` on a focused date field opens a popup calendar for that
  field (A3).
- **What it shows:** one month as a grid of weeks starting on Monday, with
  the month and year above it. The cursor day is in reverse video, and the
  days the view refuses are dim (see *Dimmed days*).
- **Where it starts:**
  - on the date in the field when the field holds a valid date;
  - otherwise on the field's applied date;
  - otherwise, when the field is applied empty (such as Net worth's
    `earliest`), on today.
- **Keys:**

  | Key | Does |
  |---|---|
  | `h` / `left`, `l` / `right` | Previous and next day |
  | `k` / `up`, `j` / `down` | Previous and next week |
  | `[`, `]` | Previous and next month, on the same day or the month's last day when the day does not exist |
  | `{`, `}` | Previous and next year, with the same clamping |
  | `t` | Jump to today |
  | `enter` | Choose the cursor date: put it into the field as `YYYY-MM-DD`, close the calendar, return focus to the field, and apply the range. On a dimmed day it does nothing but say why |
  | `escape` | Close the calendar, leaving the field as it was and querying nothing |

  Moving past the edge of the month shows the adjacent month. The cursor
  moves across dimmed days like any other.
- **Choosing applies the range.** Choosing a `from` or a `to` applies the
  range the two fields then hold, and the view shows it at once. No second
  `enter` is needed. A typed date still applies with `enter` in the field
  (A2).
- **A refused range** comes from a pick or from typing. Then:
  - nothing is queried, and the view keeps the last good range and what it
    showed for it;
  - the field the refusal is about is red: the field whose text is not a
    date, or else the field just chosen or typed;
  - the status line shows the view's existing message unchanged, for example
    `to: 2026-12-13 is after today` on Spending, or the `kohle-cli
    entries-in-period` message on Accounts;
  - choosing or typing the other end fixes it. The red mark clears as soon as
    a range applies, or when `escape` in the field puts back the applied
    range.
- **Dimmed days** are the days the view would refuse for that field, given
  today and the other field. The other field counts as the date it holds,
  applied or not, or the default its emptied form stands for. Text in it that
  is not a date bounds nothing, and a choice is then refused for that field.

  | Range header | `from` refuses | `to` refuses |
  |---|---|---|
  | Accounts | on or after `to` | on or before `from`. The future is allowed |
  | Spending, Budget, Net worth chart | after `to` | before `from`, and after today |

  This is what each view refuses today: the Statement's query refuses a
  `from` on or after the `to`, so a one-day range is refused there. Spending,
  Budget and Net worth refuse a `from` after the `to` and a `to` after
  today, so a one-day range is allowed. On these three an emptied field is
  always valid: Net worth's `earliest`, Spending's and Budget's default
  `from`, and an empty `to` meaning today. With `from` emptied, their `to`
  calendar dims only the days after today. On Accounts an emptied field is
  not a date, as today.
- **One rule, two uses.** Each view states its limits once, as the bounds a
  field may take given today and the other field, and both the dimming and
  the refusal on apply come from that statement. So a day is dimmed exactly
  when applying it would be refused, and choosing it shows the message
  applying it would show. How a view hands its limits to the calendar is the
  architect's.
- **Typing stays (A2).** A typed date, an emptied field and its default, and
  every typed-range message work as today, except that a refused range is
  handled as above.
- **Other keys are off while it is open.** The view's keys, the shell's keys
  and the palette do not act.
- **Size.** It fits inside an 80×24 terminal. On a reader device it works the
  same.

### Help

- **Opening and closing:** `?` opens a popup listing the keymap (A8).
  `escape` or `?` closes it.
- **Palette:** the palette's `Keys` entry opens the same popup.
- **What it lists:**
  - the shell's keys;
  - the current view's keys, with the pane and range keys;
  - the calendar's keys, under a heading of their own.
- **It follows state.** What it lists matches what the view answers to at
  that moment. For example, it shows `v` as Chart or Table, whichever `v`
  leads to, which the footer showed until now.
- **Inside a text field,** including a date field, `?` types into the field
  and does not open the help.

### Net worth, Spending, Budget, History

- Each is full-screen and otherwise unchanged:
  - Net worth keeps its snapshot, chart, `v`, `s` and range;
  - Spending keeps its strip, bars, drill-down and `[` / `]`;
  - Budget keeps its strip, table, bars and `v`;
  - History keeps its table and `u` on the selected group.
- Each range header gains the calendar.

## Goals

- **Views come from the palette.**
  - Testable: the shell has no tab bar and no footer.
  - Testable: `:` then `networth` then `enter` shows Net worth, and the
    header names it.
  - Testable: each of `1` to `5` shows its view.
  - Testable: `escape` returns to the previous view.
- **Accounts follows the cursor.**
  - Testable: with two leaf accounts that have lines, `j` from the first
    shows the second's lines in the right pane, matching `kohle-cli
    entries-in-period` for that account and range.
  - Testable: after a burst of `j` presses, the right pane names the
    highlighted account.
  - Testable: `enter` on an account opens no other view, and toggles collapse
    on a parent.
  - Testable: `l` then `e` on a line edits its description. `h` returns focus
    to the left pane with the cursor where it was.
  - Testable: `m` moves an account under the picked parent as `kohle-cli
    move-account` does, and `u` undoes it.
  - Testable: the right-pane range survives moving the cursor, `r`, and
    leaving and returning to Accounts.
- **The calendar picks dates.**
  - Testable: on each of the four range headers, `f` then `down` opens the
    calendar on the field's date.
  - Testable: `]` and `enter` put the same day of the next month into the
    field. A day missing from that month is clamped: from `2026-01-31`, `]`
    gives `2026-02-28`.
  - Testable: choosing a `to` in the calendar, with no further key, makes
    the view show that range: on Accounts the right pane matches `kohle-cli
    entries-in-period` for it, and on Spending the bars match `kohle-cli
    spending` for it.
  - Testable: a typed `to` followed by `enter` in the field still applies.
  - Testable: `escape` in the calendar leaves the field unchanged and
    queries nothing.
- **The calendar blocks refused days.**
  - Testable: on Spending, Budget and the Net worth chart, the `to` calendar
    dims tomorrow, and `enter` on it leaves the field and the view unchanged
    and shows `to: <tomorrow> is after today`.
  - Testable: the `to` calendar dims the `from` day on Accounts and not on
    Spending. Choosing it on Spending applies a one-day range.
  - Testable: on Accounts, the `from` calendar dims the `to` day and the
    days after it.
  - Testable: the cursor moves onto and across a dimmed day.
  - Testable: on Net worth with `from` emptied, the `to` calendar dims only
    the days after today, and choosing a `to` applies with `from` still
    `earliest`.
  - Testable: on each of the four range headers, over a month either side of
    the applied range, a day is dimmed exactly when typing it and pressing
    `enter` is refused.
- **A refused range keeps the last good one.**
  - Testable: on Accounts, typing a `to` equal to the `from` and `enter`
    keeps the right pane's lines, marks `to` red, and shows the `kohle-cli
    entries-in-period` message.
  - Testable: choosing an earlier `from` in the calendar then applies the
    range and clears the red mark.
  - Testable: on Spending, typing a `to` after today and `enter` keeps the
    bars and marks `to` red. `escape` in the field puts back the applied
    range and clears the mark.
- **Help replaces the footer.**
  - Testable: `?` lists every binding the shell and the current view have
    active at that moment.
  - Testable: on Net worth the entry for `v` reads Chart, then Table after
    `v`.
  - Testable: `?` typed in a date field goes into the field.
- **Rules still hold.**
  - Testable: the existing guarantee tests still pass, covering:
    - no `UnitOfWork` in `kohle/app/tui/`;
    - browsing every screen writes no group, now including cursor movement
      in Accounts, opening the calendar and help, and choosing dates;
    - every write is refused on a reader device, now including `m`;
    - CLI output matches the baseline.
- **Narrow terminals.** Testable: a pilot at 80×24 shows Accounts with both
  panes and opens the calendar, and the TUI keeps running.
- **Docs.**
  - `docs/tui.md` describes:
    - the shell without tabs or footer, and the palette and digit keys;
    - the help key;
    - Accounts with two panes, replacing the Statement section;
    - the calendar, wherever a range is described, with its dimmed days;
    - a refused range keeping the last good one with the field in red,
      replacing the Statement's "the table is emptied".
  - `docs/demo/tui.tape` and its gif are regenerated.
  - `AGENTS.md`'s TUI sentence no longer says "on its own tab".

## Out of scope

- **A unit or account inspection pane on Net worth.** It is a possible later
  addition.
- **Panes on Budget, History or Spending.** Spending's label, bar and
  percentage stay one view.
- **Changing what any view computes or shows,** beyond the Accounts columns
  in A5, and changing any CLI command.
- **A file browser for Import,** themes or configurable colours, and
  configurable keys.
- **Snapping ranges** to budget or payday periods, and stepping the Budget or
  Net worth range.

## Technical Approach

- **Stack:**
  - Python 3.12, Textual pinned at 7.5.0, and the layering and `Result`
    values in `AGENTS.md`.
  - No migration and no new use case.
  - The right pane reuses `QueryAccountStatement`, and `m` reuses
    `MoveAccount` through the existing column-editor path or an equivalent.
- **Precondition:** the uncommitted shell work on `tui-shell-ux` (the hidden
  Statement tab, the Import dialog, the tab order, the signed quantity) is
  committed first. This feature removes the tab machinery that work last
  touched.
- **Places this touches:**
  - `kohle/app/tui/tui.py`: the shell, `VIEWS`, the palette commands, the
    header, the help, and the removal of `TabbedContent` and `Footer`;
  - `kohle/app/tui/views/accounts.py` and `statement.py`, which become the two
    panes;
  - `kohle/app/tui/widgets/range_bar.py` and a new calendar widget;
  - the TUI tests that name tabs, the footer or `open_statement`;
  - `docs/tui.md`, `docs/demo/tui.tape` and its gif, and `AGENTS.md`.
- **Slice order** (this is also the effort estimate). Each slice stands
  alone:
  1. The shell: no tab bar and no footer, the header names the view, palette
     and digit keys, and the `?` help.
  2. Accounts as two panes: the cursor-following right pane, `h` / `l`
     between panes, `enter` collapse, `m` move, and no Statement view.
  3. The calendar popup on the shared range fields, live on all four range
     headers.
  4. Docs, guarantee tests, and the regenerated gif.

### Left to the architect

- How the right pane avoids a read per keystroke during a fast `j` burst,
  within the rule that it ends on the highlighted account. One example is a
  short debounce.
- Pane widths, and how the focused pane is distinguished within the palette.
- The help popup's layout, and whether it builds on Textual's key panel.
- How the calendar is drawn, and where it pops up relative to its field.
- How each view states its limits once and hands them to the calendar, and
  how a field shows red. The Accounts limit must match `_period_lines`' rule
  and Spending's, Budget's and Net worth's must match `kohle/app/parsing.py`,
  so the dimming and the refusal cannot drift apart.

## Open Questions

None that block. A1 to A8 are assumptions, and the user confirms or flips
them at freeze.
