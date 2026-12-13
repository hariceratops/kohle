# Terminal interface

`kohle-tui` is a terminal application over the same ledger and the same use
cases as `kohle-cli`. This page lists what it shows and the keys it answers
to. It starts with the Accounts view.

![kohle-tui tour](demo/tui.gif)

## Starting

```sh
kohle-tui
```

It finds the ledger the same way `kohle-cli` does (see
[Where the ledger lives](getting-started.md#where-the-ledger-lives)) and
checks the schema revision before any screen shows. A missing ledger, a
ledger behind or ahead of this kohle, or a bad `config.toml` stops it with
the line `kohle-cli` prints for the same fault, such as `Error: no ledger at
...; run `kohle-cli init``, and exit code 1. Nothing is created or upgraded:
`kohle-cli init` and `kohle-cli migrate` do that.

## The shell

```text
 kohle  Accounts                                                        READER
┌──────────────────────────────────────────────────────────────────────────┐
│ account                  IBAN                                              │
│ ▾ Assets                 -                                                 │
│     Checking             DE89370400440532013000                            │
│ Groceries                -                                                 │
└──────────────────────────────────────────────────────────────────────────┘
 Last message or error
 : palette  ? keys
```

- The shell shows one view at a time, full screen. Choose a view from the
  command palette (`:` or `ctrl+p`, which matches fuzzily, so `networth` offers
  `Net worth`) or with `1` to `6`. Importing opens a dialog with `i`.
- The header shows `kohle`, the name of the view you are on in bold, and a
  `READER` badge on a device whose `ledger.mode` is
  `reader`.
- The status line shows the last message, or the last error in red, until the
  next one replaces it. A long message wraps to at most three lines. The line
  under it hints at the two keys that find all the others: `:` and `?`.
- `?`, or `Keys` in the palette, opens a popup listing every key the shell and
  the current view answer to right now, so it follows the state: on Net worth
  `v` reads `Chart`, and `Table` after you press it. `escape` or `?` closes
  it, `j` and `k` scroll it, and it writes nothing. In a text field `?` types.

A view loads when it is shown and again on `r`. kohle does not watch the
ledger file, so a change made elsewhere shows after the next refresh.

## Keys

| Key | Does |
|---|---|
| `1`, `2`, `3`, `4`, `5`, `6` | Show Accounts, Net worth, Spending, Budget, History, About |
| `?` | Show the keys this view answers to; `escape` or `?` closes them |
| `i` | Open the Import dialog for a bank statement over any view |
| `t` | Open the Import trades dialog, for a broker file, over any view |
| `v` | On Net worth and Budget: switch between the table and the chart (the help shows `Chart` or `Table`) |
| `s` | On the Net worth chart: cycle the sample dates |
| `r` | Refresh the current view |
| `u` | Undo the newest change still in effect, anywhere in the ledger (on History, the selected group) |
| `ctrl+r` | Redo: revert the newest undo |
| `escape` | Go back to the previous view; on the first view it does nothing |
| `:`, `ctrl+p` | Open the command palette, which lists the same views, Import statement, the chart and table switches, Undo, Redo, Refresh, Keys (the help) and Quit |
| `q`, `ctrl+q` | Quit |

In every table:

| Key | Does |
|---|---|
| `j` / `down`, `k` / `up` | Move down and up |
| `gg` / `home`, `G` / `end` | Jump to the first and last row |
| `/` | Filter the rows by what they show, ignoring case; `enter` keeps the filter and `escape` clears it |
| `e` | Edit the cell under the cursor (in the right pane of Accounts, the line's description), where the table has an editable column; `w` / `b` move to the next and previous column first |

While the filter is open, every key types into it, and the keys above stay off
until it closes.

## Accounts

Accounts has two panes. The left pane is the accounts tree, each account with
its name, type and IBAN, children indented under their parent. A heading row
for each type that has accounts comes first: Income, Assets, Liabilities,
Expenses, in that order, with that type's top-level accounts under it. Every
set of siblings is sorted by name. A heading is not an account: the right pane
shows no lines for it and `e` and `m` refuse it, but `enter` collapses it and
the filter matches it. Accounts opens on the first account. `-` means the account
has no IBAN. The right pane shows the lines posted to the
account the cursor is on, and follows the cursor: move down the tree and the
right pane shows the next account. It reads once the cursor has rested for a
moment, so a quick run of `j` presses reads once, and always ends on the
highlighted account.

A line whose description starts with `Classify: ` or `Reclassify: ` (the entry
classifying a line posts) shows without that prefix; the stored text, the CLI
and History keep it.

The right pane shows the account's balance in euros at both ends of the range:
`Opening` at the top right is the balance the day before the range starts and
`Closing` at the bottom right the balance on its last day. Holdings are valued
as `kohle-cli report balance` values them (a security with no price falls back to its
cost), and a parent adds up its subtree. Signs are those of `kohle-cli
report balance`: debits are positive and credits negative on every account, so an
asset you hold is positive and an income or liability account usually shows a
negative balance. An expense account shows the same pair. For an account held
only in euros, the opening balance plus the lines is the closing balance.

Accounts opens with the left pane focused. The tree takes 30% of the width and
the lines the rest; `<` and `>` change the split, and kohle keeps it while it
runs.

| Key | Does |
|---|---|
| `h` / `left` | Focus the left pane (the tree) |
| `l` / `right` | Focus the right pane (the lines) |
| `w` / `b` | In the tree, move to the next and previous column |
| `enter` | In the tree, collapse or expand an account that has children; on an account with none it does nothing |
| `e` | Edit the cell: account or IBAN in the tree, the description on a line |
| `m` | In the tree, move the account under another parent (see below) |
| `<` / `>` | Narrow or widen the tree by 5 points of the width, between 15% and 70% |
| `f`, `[`, `]` | The range keys, from either pane (see below) |

Both panes keep a cursor. The focused pane's cursor is in reverse video and
the other pane's is reverse and dim, so you can see which account the right
pane is showing while you are in it. `escape` in either pane goes back to the
previous view, not to the other pane; `h` returns to the tree. While an input,
the filter or a picker is open, `h` and `l` type into it and do not change
pane.

Collapsed accounts and the cursor position stay as they are across a refresh.
An active filter keeps the parents of the accounts it matches. With no account
highlighted, for an empty ledger or a filter that matches nothing, the right
pane says `No account is highlighted` and its table is empty. A parent account
shows its name and an empty table, because only leaf accounts carry lines.

### Editing an account

Press `e` on the cell to change, or `m` to move the account. The edit is the same as the matching
`kohle-cli` command, so it is one undo step, and the status line says what
`kohle-cli` would say.

| Cell | Command it matches | How |
|---|---|---|
| account | `kohle-cli account rename` | An input opens over the cell holding the name. `enter` saves. |
| IBAN | `kohle-cli account set-iban` | An input opens over the cell holding the IBAN. `enter` saves, and `ctrl+x` clears the IBAN. An emptied input is refused, so clearing is always deliberate. |
| parent (`m`) | `kohle-cli account move` | `m` works on the highlighted account, whichever column the cursor is in, and only while the tree has focus. A picker lists every other account by name, with `(top level)` first and the current parent highlighted. Type to filter, `up` and `down` to move, `enter` to choose. |

`escape` closes the input or the picker and writes nothing. While one is open
every key types into it: `1` to `5`, `i`, `r`, `u` and `ctrl+r` do not switch
views, refresh, undo or redo, and `ctrl+p` does not open the palette.
`ctrl+x` clears only in the IBAN input; in the account input it cuts selected
text as usual.

A refused edit stays open with what you typed, shows the message `kohle-cli`
would print, and writes nothing, so you can correct it or press `escape`. Such
refusals include a name another account already has, an empty IBAN, and a
parent that already has postings. An edit that changes nothing writes nothing
and says `nothing changed`. Undo it afterwards like any other change: renaming
`Groceris` to `Groceries` and pressing `u` shows `Groceris` again, and
`ctrl+r` shows `Groceries`.

On a reader device `e` is refused with the reader message before an input
opens.

### The right pane

The right pane lists the lines posted to the highlighted account over a date
range, one row per line: the entry's date and description, and its quantity
and unit. The quantity is `+` for a debit and `-` for a credit, on every
account, which is the sign `kohle-cli report balance` gives its net quantity: money
into your checking account is `+`, money out is `-`, and the salary account
shows its credits as `-`. There is no running balance. It lists the same lines as
`kohle-cli ledger-entries list` for the same account and range, which shows the
debit or credit (`dr`, `cr`) instead of a sign, and quantities are shown in
full instead of rounded to cents.

```text
 Checking
 from [2026-03-01] to [2026-03-30]
┌──────────────────────────────────────────────────────────────────────────┐
│ date         description              quantity    unit                   │
│ 2026-03-05   market                   -12.5       EUR                    │
│ 2026-03-10   bakery                   -4          EUR                    │
└──────────────────────────────────────────────────────────────────────────┘
```

The range is two typed dates, `YYYY-MM-DD`. It starts as the 30 days ending
today and stays as you left it when the cursor moves to another account, on
`r`, and when you leave Accounts and come back. It does not snap to budget or
payday periods.

| Key | Does |
|---|---|
| `f` | Edit the range: focus the `from` field |
| `tab`, `shift+tab` | Move between the tree, `from`, `to` and the lines |
| `enter` in a field | Apply the typed range |
| `escape` in a field | Put back the applied range and return to the lines |
| `down` in a field | Open the calendar under the field (see [Dates and the calendar](#dates-and-the-calendar)) |
| `[` | Shift the range back by its own length |
| `]` | Shift the range forward by its own length |

`[` and `]` move to the adjacent range of the same inclusive length: from
`2026-03-01` to `2026-03-30`, `]` gives `2026-03-31` to `2026-04-29`. They step
from the applied range, not from text you have typed but not applied.

A date that is not a date shows `from: '2026-13-01' is not a date YYYY-MM-DD`
in the status line and nothing is queried. A range whose `to` is not after its
`from` is refused with the message `kohle-cli ledger-entries list` prints, so a
one-day range is refused too. A refused range queries nothing and keeps the
last good range and its lines. The field the refusal is about turns red: the
field whose text is not a date, else the field you pressed `enter` in. The red
clears when a range applies, when you press `escape` in a field (which puts
back the applied range), or on `r`. The same holds for the Spending, Budget
and Net worth ranges.

### Dates and the calendar

`down` in a date field opens a month calendar under it, Monday first, with the
month and year above the days. It opens on the date in the field, else on the
range's applied date, else on today. Focusing a field opens nothing, so `tab`
still walks the fields. It is described here on the Accounts range; the same
field opens it on the Spending, Budget and Net worth ranges, which dim their
own refused days (see each range's description).

```text
 from [2026-03-01] to [2026-03-30]
                              ╭ to ──────────────────╮
                              │    March 2026        │
                              │ Mo Tu We Th Fr Sa Su │
                              │                    1 │
                              │  2  3  4  5  6  7  8 │
                              │ ...                  │
                              ╰──────────────────────╯
```

| Key | Does |
|---|---|
| `h` / `left`, `l` / `right` | Move a day back and forward |
| `k` / `up`, `j` / `down` | Move a week back and forward |
| `[`, `]` | Move a month back and forward; a day past the month's end becomes its last day, so `2026-01-31` and `]` give `2026-02-28` |
| `{`, `}` | Move a year back and forward, the same way |
| `t` | Go to today |
| `enter` | Choose the day under the cursor |
| `escape` | Close the calendar and leave the field as it was |

`enter` on a day puts it in the field as `YYYY-MM-DD`, closes the calendar,
returns focus to the field and applies the range at once, exactly as if you
had typed the date and pressed `enter`: the lines are those `kohle-cli
ledger-entries list` prints for it.

Days the view would refuse are dim. On the Accounts `to` calendar that is the
`from` day and earlier; on the `from` calendar it is the `to` day and later.
The cursor moves over dim days like any other, but `enter` on one does
nothing but show, in the status line, the message applying it would show.
A field that holds text that is not a date bounds nothing. Typing a date and
pressing `enter` still works as before.

While the calendar is open the view's keys, the shell's keys and the command
palette do not act. It writes nothing, so it works on a reader device, and it
fits an 80 by 24 terminal. `?` lists its keys under Calendar.

On Spending, Budget and the Net worth chart the `from` calendar dims the days
after the `to`, and the `to` calendar dims the days before the `from` and after
today. A one-day range is allowed, so the `to` calendar does not dim the `from`
day. Choosing tomorrow as a `to` changes nothing and shows, for example, `to:
2026-12-13 is after today`. When the `to` is already after today in its
field, every `from` day is dim, since each would be refused with that message.

### Editing a description

Press `e` on a line to change its entry's description. The edit is the same as
`kohle-cli ledger-entries set-description`: an input opens over the description holding
the current text, `enter` saves, and `escape` closes it and writes nothing. It
is one undo step, and the status line says `Set the description of entry 12`.

An entry that was imported keeps the bank's description. The edit is refused
with the message `kohle-cli` prints, the input stays open with what you typed,
and nothing is written; press `escape` to close it. Typing the description the
entry already has writes nothing and says `Entry 12 already has that
description; nothing changed`, imported or not. On a reader device `e` is
refused with the reader message before an input opens.

## Net worth

A snapshot of net worth as of today, valued at the latest stored close, with the
same figures as `kohle-cli report net-worth`. There is no period control.

```text
 Net worth 1500.00 at market · 1450.00 at cost · as of 2026-03-30 · 1 of 2 holdings estimated (1 stale, 0 at cost)
┌──────────────────────────────────────────────────────────────────────────────────────────────┐
│ section       unit  quantity  price  quoted in  price date  market value  at cost  flag       │
│ Own accounts  EUR   1200      -      -          -           1200.00       1200.00  -          │
│ Own accounts  ACME  10        12.00  EUR        2026-03-29  120.00        100.00   -          │
│ Own accounts  OLDX  3         60.00  EUR        2026-02-28  180.00        150.00   stale (2026-02-28) │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
┌──────────────────────────────┐
│ currency  market value  in EUR │
│ EUR       1500.00       1500.00 │
└──────────────────────────────┘
```

- The strip on top shows the total at market, the total at cost, the date, and
  how many holdings are estimated, in the same words as the CLI.
- The holdings table lists your own accounts and then receivables (People). The
  `flag` column reads `stale (date)` when the latest close is older than seven
  days and `no price (at cost)` when there is none, and `-` otherwise. Quantities
  are shown in full.
- Below it, per-currency subtotals. They are hidden when everything is in euros,
  as the CLI prints nothing then.
- Stale and estimated values are amber: the market value and flag of a flagged
  holding, and the estimates line in the strip when any holding is estimated.
  Nothing else on the screen is coloured.

The screen reloads when shown and on `r`, so run `kohle-cli price fetch` and
press `r` to see new closes.

### Net worth over time

`v` replaces the snapshot with net worth over time, the rows `kohle-cli
report net-worth-history` prints for the same range. `v` brings the snapshot back
unchanged. The view you left on is the one you find when you return, until you
quit. The palette has `Net worth chart` and `Net worth table` for the same
switch, and `Net worth sample dates` for `s`.

```text
 from [earliest  ] to [2026-12-08]
 all samples · first 12000.00 (2024-01-31) · last 15234.10 (2026-12-08) · change +3234.10 · min 11800.00 (2024-03-15) · max 15400.00 (2026-11-30)
 15400.00 ┤                                   ⢀⡠⠔⠒⠉⠉⠒⠢
          │                       ⢀⣀⠤⠔⠒⠊⠉
 13600.00 ┤            ⣀⡠⠤⠒⠊⠉⠁
          │   ⢀⣀⠤⠔⠒⠉
 11800.00 ┤⠔⠊⠁
          └──────────────────────────────────────────────
           2024-01-31                           2026-12-08
```

- There are two lines drawn in braille: net worth at market, and at cost,
  dimmed. The horizontal axis is time, so uneven gaps between samples show as
  they are. The vertical axis labels the highest, middle and lowest values.
- A sample where any holding is estimated is amber on the market line, one
  cell per sample. Nothing else is coloured.
- The chart has its own range, as two typed dates. It starts as the earliest
  ledger entry through today, as the CLI does. An emptied `from` means the
  earliest entry and shows `earliest`; an emptied `to` is today. There is no
  stepping. The range stays as you applied it until you change it.
- `down` in either field opens the calendar (see [Dates and the
  calendar](#dates-and-the-calendar)). The `from` calendar dims the days after
  the `to`; the `to` calendar dims the days before the `from` and after today.
  With `from` emptied, which means `earliest`, the `to` calendar dims only the
  days after today, and a chosen `to` applies with `from` still `earliest`.
- `s` cycles the sample dates through all, `mid-month` and `salary`, starting
  at all, as `--role` does. The sample dated `to` is always shown. The line
  above the chart starts with the selection, then gives the first and last
  value at market with their dates, the change, and the minimum and maximum.
  A figure from an estimated sample is amber.
- With one sample the chart shows that sample, in the middle. When the read
  fails the status line shows the error and the chart is emptied.
- Below the minimum size the chart shows a message that points back to `v`
  (see [Narrow terminals](#narrow-terminals)).

| Key | Does |
|---|---|
| `v` | Switch between the snapshot and the chart; the help shows `Chart` or `Table`, whichever `v` leads to |
| `s` | Cycle the sample dates: all, `mid-month`, `salary` |
| `f` | Edit the range: focus the `from` field |
| `tab`, `shift+tab` | Move between `from`, `to` and the chart |
| `enter` in a field | Apply the typed range |
| `escape` in a field | Put back the applied range and return to the chart |

The range refusals are Budget's, with the field named: `to: 2027-01-01 is
after today`, and `from: 2026-12-10 is after the last date 2026-12-06`. The
chart keeps the last applied range.

## Spending

Net spending per expense category over a date range, as bars, with the same
rows and amounts as `kohle-cli report spending` for the same range. Press `3` to open
it.

```text
 Net spending 1214.56, 2026-06-01 to 2026-06-30 · all categories
 from [2026-06-01] to [2026-06-30]
                      0                                        600.00
 Food/                ████████████████████████████████████████ 600.00  49.0%
 Rent                 ████████████████████████████████████████ 600.00  49.0%
 Unclassified Expense █▌                                        24.56   2.0%
 Below zero: Gifts -10.00
```

- One bar per category, largest first, labelled with its amount and its share
  of the categories above zero. All bars share one money scale, so their
  lengths compare. A name ending in `/` has sub-accounts.
- The range is two typed dates, `YYYY-MM-DD`, and starts as the 30 days ending
  today, as `kohle-cli report spending` does. An emptied field means its default: an
  empty `to` is today, an empty `from` is 29 days before the `to`. The range
  stays as you applied it until you change it.
- `down` in either field opens the calendar (see [Dates and the
  calendar](#dates-and-the-calendar)). The `from` calendar dims the days after
  the `to`; the `to` calendar dims the days before the `from` and after today.
  With `from` emptied, the `to` calendar dims only the days after today. A
  chosen day applies the range at once, so the bars are those `kohle-cli
  report spending` prints for it.
- Categories that net below zero, because refunds outweigh spending, are not
  bars. They are listed as text under the chart: `Below zero: Gifts -10.00`.
- The strip on top shows the net spending of the level you are looking at,
  the range, and where you are: `all categories`, or a path such as `Food ›
  Groceries`.
- Colour is not used: the bars and labels are plain.

| Key | Does |
|---|---|
| `j` / `down`, `k` / `up` | Move the selected category; `gg` / `home` and `G` / `end` jump to the first and last. The rows scroll when there are more than fit |
| `enter` | Show the selected category's sub-accounts over the same range |
| `escape` | Go up one level; at the top level, go back to the previous view |
| `f` | Edit the range: focus the `from` field |
| `tab`, `shift+tab` | Move between `from`, `to` and the bars |
| `enter` in a field | Apply the typed range |
| `escape` in a field | Put back the applied range and return to the bars |
| `[` | Shift the range back by its own length |
| `]` | Shift the range forward by its own length |

### Drilling down

`enter` on a category with sub-accounts shows them, with their own amounts and
shares of that category, over the same range, and the strip names the path.
`enter` on a category with none says `Groceries has no sub-accounts` in the
status line. `escape` goes up one level, back to the category you came from.
Changing the range keeps the level you are on. When the category has no
spending in the new range the screen says `No spending under Food in this
range`, and `escape` still goes up. Categories below zero are not selectable;
`kohle-cli report spending` lists their sub-accounts as well.

### Ranges and messages

`[` and `]` step as in the Accounts right pane. Spending refuses a `to` after today, as
the CLI does, so `]` from a range that ends today shows `to: 2026-07-30 is
after today` and keeps the range. A date that is not a date shows `from:
'2026-13-01' is not a date YYYY-MM-DD`, and a `from` after the `to` is
refused with the CLI's text; in each case nothing is queried and the bars
stay as they were.

With no spending in the range the screen says `No spending in this range`.
When only refunds remain it says `No spending above zero in this range` and
lists them below.

### Small terminals

Below the chart minimum (40 columns by 10 rows of the chart's own space, see
[Narrow terminals](#narrow-terminals)) Spending does not show a message. It
lists the rows as plain text, name and amount and share, without bars or axis.
The keys still work: you can move, press `enter` to drill and `escape` to go
up.

## Budget

Spending against caps over a date range, with the same rows as
`kohle-cli report budget` for the same range.

```text
 Spent 1400.00 of 1100.00 capped, 2026-01-01 to 2026-02-12
 from [2026-01-01] to [2026-02-12]
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ account               from        to          cap     spent    over/under  note          │
│ Food                  2026-01-01  2026-01-31  300.00  100.00   -200.00      -             │
│ Food                  2026-02-01  2026-02-28  300.00  950.00   650.00       over, partial day 12 of 28 │
│ Unclassified Expense  2026-01-01  2026-02-12  -       7.00     -           -             │
│ (uncapped)            2026-01-01  2026-02-12  -       0.00     -           -             │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

- The range is two typed dates, `YYYY-MM-DD`. It starts as 1 January of this
  year through today, as `kohle-cli report budget` does. An emptied field means its
  default: an empty `to` is today, an empty `from` is 1 January of the `to`
  year. The range stays as you applied it until you change it. There is no
  stepping.
- `down` in either field opens the calendar (see [Dates and the
  calendar](#dates-and-the-calendar)). The `from` calendar dims the days after
  the `to`; the `to` calendar dims the days before the `from` and after today.
  With `from` emptied, the `to` calendar dims only the days after today.
- Each cap period that overlaps the range has a row with its own start and end,
  which may reach past the range, its cap, what was spent in it, how far over
  (positive) or under (negative) the cap it is, and a note: `over`, `short`,
  or `partial day N of M` for the running period. Periods are the cap's own
  recurrence, not months.
- The `Unclassified Expense` and `(uncapped)` rows follow, with the range as
  their dates.
- Overshoot is red: the over/under and note cells of an over-cap row, and the
  spent total in the strip when it exceeds the capped total.
- The strip sums the spent and the cap of the cap-period rows shown. It leaves
  out the two summary rows. A cap on a parent and on its child count the
  child's spending twice, and periods are shown whole, even where they reach
  past the range.

| Key | Does |
|---|---|
| `v` | Switch between the table and the bars; the help shows `Chart` or `Table`, whichever `v` leads to |
| `f` | Edit the range: focus the `from` field |
| `tab`, `shift+tab` | Move between `from`, `to` and the table or the bars |
| `enter` in a field | Apply the typed range |
| `escape` in a field | Put back the applied range and return to the table or the bars |

A date that is not a date shows `from: '2026-13-01' is not a date YYYY-MM-DD`
in the status line and nothing is queried. A `to` after today shows `to:
2027-01-01 is after today`, and a `from` after the `to` shows `from:
2026-12-10 is after the last date 2026-12-06`: the messages `kohle-cli report budget`
prints, with the field named. The table and the bars keep the last applied
range.

### Budget bars

`v` replaces the table with one bar per cap-period row, grouped by account and
labelled by the period's start. The strip and the range fields stay above, and
the range keys work in either view. The table keeps its rows, filter and cursor
while the bars are shown, and `v` brings it back unchanged. The view you left
on is the one you find when you return to Budget, until you quit. The palette
has `Budget chart` and `Budget table` for the same switch.

```text
 Spent 1400.00 of 1100.00 capped, 2026-01-01 to 2026-02-12
 from [2026-01-01] to [2026-02-12]
              0                                  cap          150%
 Food
   2026-01-01 ████▌                              │      100.00 / 300.00
   2026-02-01 ██████████████████████████████████████████████» 950.00 / 300.00 +650.00 day 12 of 28
 Unclassified Expense 7.00 · (uncapped) 0.00
```

- Each bar is scaled to its own cap, so a 50 cap and a 1000 cap compare. The
  axis runs from 0 to 150 % of the cap, with the cap marked `│` at the same
  column on every row.
- The label is `spent / cap`, and the running period adds `day N of M`.
- Red appears only on a period over its cap: the part of the bar past the cap
  mark and the overshoot amount, such as `+650.00`, in its own column. A bar
  more than 50 % past its cap fills to the end and finishes in `»`, so the
  amount is what says how far.
- `Unclassified Expense` and `(uncapped)` are not bars: their totals are the
  line under the chart.
- With no cap period in the range the chart says `No cap periods in this
  range`. When the read fails the status line shows the error and the bars
  are emptied, as the table is.
- Use `j` / `down`, `k` / `up`, `gg` / `home` and `G` / `end` to move the
  selected row when there are more rows than fit.

## History

Every operation group in the ledger, newest first, as `kohle-cli
history` lists them (one row per group, without the changes).

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ group  time              label                              undo         │
│ 3      2026-03-12 09:41  account add Savings                -            │
│ 2      2026-03-12 09:40  account rename Checking → Current  undone by 4  │
│ 1      2026-03-12 09:40  account add Checking               not undoable │
└──────────────────────────────────────────────────────────────────────────┘
```

- `time` is local time, and `undo` reads `not undoable`, `undone by N` or `-`,
  as in the CLI. Groups that are not undoable or are already undone are dimmed.
  Whether a later group blocks an undo is known only by trying it.

| Key | Does |
|---|---|
| `u` | Undo the selected group |
| `ctrl+r` | Redo the newest undo |

Anywhere in kohle, `u` undoes the newest write still in effect and `ctrl+r`
redoes the newest undo, as `kohle-cli undo` and `kohle-cli redo` do, with no
confirmation. The status line says `Undid group 5: <label>` or `Redid group 5:
<label>`, and the current screen reloads. An undo or redo that cannot be done
shows the message `kohle-cli` prints, naming the groups in the way, and writes
nothing. Both keys are off while a filter is open.

## About

`6`, or `About` in the palette, shows where this kohle runs: its version, the
ledger file it opened, the `config.toml` it reads (shown whether or not the
file exists) and the mode, `writer` or `reader (browse only)`. It is how to
check which ledger you are in, since the header does not carry the path.

## Import

Imports a statement file through an installed importer plugin, as
`kohle-cli import` does: the plugin reads the file, then the same use
case writes the entries as one operation group, which `kohle-cli
history` shows. There are two dialogs over the current view, and
`escape` closes either:

- `i`, or `Import statement` in the command palette, for a bank statement. Every
  row posts to one account.
- `t`, or `Import trades` in the palette, for a broker file. Trades also move
  securities, so this dialog adds the instrument account that holds them.

```text
          Import a statement
 plugin
 [kohle-deutsche-bank        v]
 cash account
 [Checking                    ]
 file
 [~/statements/march.csv      ]
 right completes a suggestion
            [ Import ]
```

The trades dialog has an `instrument account` field between `cash account` and
`file`.

- `plugin` lists the installed importer plugins, the ones `kohle-cli
  plugin list` prints. With none installed the status line says `No
  plugins found` in the dialog and the button is off.
- `cash account` and `instrument account` are typed account names, exactly as
  in the CLI, with suggestions from your accounts as you type. `right` at the
  end of the text accepts one. A trades file imported without the instrument
  account is refused with the CLI's message.
- `file` is a typed path. `~` is expanded and a relative path is relative to
  the directory `kohle-tui` was started in. As you type, the first entry in the
  directory that starts with what you typed after the last `/` is suggested,
  and `right` accepts it; a directory ends in `/`, so `right` again goes on into
  it. Hidden files are suggested only once you type the dot. There is no file
  browser.

| Key | Does |
|---|---|
| `tab`, `shift+tab` | Move between the fields and the button |
| `enter` in `file`, or the `Import` button | Import |

On success the dialog closes, the status line says `Import succeeded, 4 entries
imported` and the screen behind reloads.

Any failure shows its message in red in the dialog and the status line, writes
nothing and leaves the dialog open with your fields as they were: a plugin
error such as a file it cannot parse, a file that cannot be read, an account
that does not exist, a statement that fails validation, or a failure part-way
through the entries. These are the messages `kohle-cli
import` prints. The keys `1`-`5`, `?`, `h`, `l`, `r` and `q` type into a
field while one has focus; `tab` to the button or press `escape` to close.

## Reader devices

On a device with `ledger.mode = "reader"` the ledger is opened read-only and
the header shows a `READER` badge. Browsing works as everywhere else: every
screen, refresh, the Accounts range, filters and the History list.

Every action that would write is refused with the message `kohle-cli` prints,
shown in the status line before anything runs, so no plugin is called and
nothing is written:

- importing a statement, with the dialog's `Import` button or `enter` in `file`;
- `u` and `ctrl+r` anywhere, `u` on History, and Undo and Redo in the command
  palette;
- `e` on an account's name or IBAN, `m` on an account, and on a line's description in
  the Accounts right pane. The refusal comes before an input opens, so you are not invited
  to type an edit that cannot be saved.

## Errors

A failed read shows its message in the status line and empties the screen it
was loading, rather than leaving old rows that look current. The terminal
interface keeps running; `r` tries again. In Accounts a failed read of the
right pane empties only that pane, and the tree keeps its rows.

## Narrow terminals

kohle is built to work in an 80 by 24 terminal. There Accounts shows both
panes, the header stays on the top row and the status line on the bottom row,
including after an undo. The calendar and the help popup fit inside the
screen, and the help scrolls with `j` and `k`. Resizing, even to a terminal
smaller than that, never stops kohle.

A chart needs a region of at least 40 columns by 10 rows, the space the chart
itself gets, which is smaller than the terminal. Below that it shows a message
instead of bars, naming the terminal size that would fit and pointing back to
the table, for example:

```text
Too small for the chart: make the terminal at least 52x21 (it is 45x18). v shows the table.
```

Resize the terminal and the chart returns. Above the minimum, a narrow chart
drops detail in this order: the axis line, then the `spent / cap` label, then
the `day N of M` note. The overshoot amount of an over-cap row is kept at every
width from the minimum up.

Spending is the exception: below the minimum it lists plain rows instead (see
[Small terminals](#small-terminals)).
