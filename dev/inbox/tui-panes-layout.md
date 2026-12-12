# TUI as full-screen views with panes, no tab bar

Sketch: `dev/inbox/tui-layout-sketch.png` (hand-drawn, four screens). Supersedes
the tab bar; the Statement-tab, tab-order and import-dialog work in
`dev/inbox/tui-ux-findings.md` is the stepping stone.

## Goal

Replace the top tab bar with full-screen views chosen from the command palette,
and lay each view out in panes so a source and its details sit side by side.
Remove the footer key hints; a help key shows the keymap instead.

## What the sketch shows

1. **Accounts.** Left pane: the accounts, one per line with its IBAN, indented
   by parent. Right pane: a `start` / `end` header and the table of the
   highlighted account's transactions. Moving down with `j` selects the next
   account and the right pane follows. This replaces `enter` opening a
   Statement.
2. **Net worth** (palette: `:` then "Networth"). A full-screen line chart,
   with `v` (and `s`) switching to the table, as today.
3. **Spending** (palette: `:` then "spending"). A date picker beside `start`
   and `end` in a header. Below it three side-by-side panes: the categories on
   the left, the bars in the middle, and the percentages on the right.

## Decisions given

- Navigation between views is by the command palette.
- A popup calendar picks dates; typing a date is inconvenient.
- A help key shows the keymap.
- `h` / `l` move between panes; `j` / `k` move within a pane.

## Answers since

- Spending's three "panes" are sections of the one bar view that exists today
  (label, bar, percentage), not panes or a table. Spending keeps its view and
  gains the date picker header.
- Budget and History are full-screen, with no panes.
- Net worth needs no pane. If a single unit or account is to be inspected, that
  is where a source-and-details pane applies.
- An 80-column terminal is not a target, but fitting it is good to have.

## Open questions

- Whether the digit keys `1`..`5` stay as shortcuts to views, or the palette is
  the only way (leaning: keep them).
- Whether the date fields still accept typed dates beside the calendar
  (leaning: keep both).
- What opens the calendar (a key on the field, or focusing it).
