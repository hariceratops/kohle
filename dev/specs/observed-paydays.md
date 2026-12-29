# Observed paydays: the salary credit sets the payday

PRD flavor: minimal (the user is both operator and consumer). Builds on
`recurrence-sweep` (`dev/specs/recurrence-sweep.md`), which is implemented.

## Overview

For the user, a month runs from one salary credit to the day before the next.
Since `recurrence-sweep`, payday is a stored, dated rule (`payday set --from
start|DATE "<rule>"`). Caps may follow it by naming `payday`, and the net-worth
`salary` sample falls on it. The user's paydays are irregular, so no rule can
express them exactly. This feature lets the salary credit that was actually
recorded set the payday. The user closes a month by importing, on payday, the
statement that carries the salary credit. No other command is needed. The
stored rule stays, with two jobs. It forecasts where the running period ends
and when the next salary is expected. It is also the fallback where no credit
has been seen. The calendar plugin is unchanged.

## Goals

- **Following payday is opt-in, and independent periods are the default.** A
  cap follows payday only when its rule is `payday`. Caps with their own rule
  (`day 1`, `workday 25`, `every 3 months from …`) keep their own periods.
  Nothing in this feature makes a cap follow payday by default. Savings
  targets, once built, follow the same principle: a target follows payday
  only when it names it.
- **Salary is marked on the dated payday entry.** `payday set --from
  start|YYYY-MM-DD "<rule>" [--employer NAME] [--account ACCOUNT]`.
  - The salary account is set here only. It is not set in the per-device
    `config.toml`, and not by a virtual account under a salary account. This
    is the user's decision.
  - The account must exist and be an income account other than
    `Unclassified Income`. Anything else is refused. A parent account is
    allowed, and its subtree counts, as with caps.
  - Replacing an entry sets every column as given, so leaving out
    `--account` clears it, as `--employer` already does.
  - The rule stays required. `payday list` shows the account (`-` when there
    is none).
  - The write is one operation group, and `undo` and `redo` handle it as they
    handle today's `payday set`.
- **Observed paydays.** Within the span of a payday entry that has an
  account, every credit to that account (or its subtree) is an observed
  payday, on its entry's date.
  - Debits to the account are ignored, and two credits on the same day count
    as one payday.
  - A bonus or other credit that should not end a month goes to a different
    income account through a classification rule. There is no amount
    threshold and no one-per-month limit.
  - A salary line still in `Unclassified Income` is not observed until it is
    classified.
  - Testable: a credit to `Salary` on 15 January cuts a period. Once it is
    reclassified to `Bonus`, the period runs on.
- **Where the rule still applies.** Each observed credit stands for the rule
  date nearest to it. Within an entry that has an account:
  - Rule dates before the one the first credit stands for are paydays (the
    fallback).
  - From then on, only observed credits are paydays. A month with no credit
    between two credits is not filled in, so that period runs from one
    credit to the next.
  - Rule dates after the one the last credit stands for are forecasts, not
    paydays.
  - An entry without an account, or with an account but no credit in its
    span, behaves as today: its rule dates are the paydays.
  - Testable (`last workday`, calendar `DE-BY`): with the December 2026
    salary seen on 22 December, the credit stands for 30 December, and the
    next forecast payday is 29 January 2027, not 31 December.
- **The running period.** Until the forecast payday it ends the day before
  that payday, so `report budget` shows `day 12 of 31` as today. From the
  forecast payday on, while no credit has been seen, it runs through today and
  is marked as overdue since the forecast date (for example `salary overdue
  since 2027-01-29`). A forecast date never becomes a payday by passing, so no
  `salary` sample is taken on it.
- **Caps and the `salary` sample follow the derived paydays.** `payday` caps
  and the `report net-worth-history` `salary` sample use one list of paydays:
  observed where seen and from the rule elsewhere, as above. `report spending`
  keeps calendar months. The only change to `report budget` is the overdue
  marker.
- **Closing a month happens on import.** There is no `close` command, and a
  closed period is not locked. Late imports, edits and reclassifications
  inside it stay allowed and are recomputed. When an import brings in an
  observed salary credit, the CLI prints one extra line, for example
  `Payday 2027-01-29 (Salary): period 2026-12-30 – 2027-01-28 closed`.
- **Inspection.** `kohle-cli payday dates [--from D --to D]` lists each
  payday with its source (`observed`, `rule` or `forecast`) and the rule date
  it stands for. A range that reaches today ends with the next forecast. It
  shows a misclassified bonus or a missing import at a glance.
- **Nothing is stored that can be recomputed.** Paydays are derived from the
  ledger on every read, and there is no closure record. The following change
  the paydays on the next read, with nothing refused and no warning:
  - importing a statement out of order (its paydays fall into place)
  - undoing or redoing an import
  - soft-deleting a salary entry
  - reclassifying its line
  - a late or missing import

  Output that was already printed or exported is not tracked.
- **Docs.** `docs/budgeting.md`, `docs/reports.md` and
  `dev/docs/command-names.md` (the `payday dates` row and `--account`) are
  each updated in the slice that changes that behaviour.

## Slices

Each slice ships on its own, in this order.

1. `--account` on payday entries, the derived paydays, and `payday dates`.
2. `payday` caps follow the derived paydays, including the running period's
   forecast end and the overdue marker in `report budget`.
3. The `salary` sample from the derived paydays.
4. The import's payday line.

Caps come before the sample because budgeting for the new year needs them.
Slice 1's read command lets the derivation be checked on its own before
anything depends on it.

## Non-Goals

- Making caps or savings targets follow payday by default (see Goals).
- Savings targets themselves, and their one-period adjustments
  (`dev/inbox/savings-targets.md`).
- Two employers at once, and gaps without pay (`payday end`).
- Exchange calendars and skipping price fetches on closed days. The calendar
  plugin is unchanged.
- TUI changes. The TUI picks up the new periods through the same use cases,
  but shows no overdue marker and no payday line on import.
- Alerting on overdue salary. That belongs to `expected-payments`, which may
  read this forecast.
- Payday months in `report spending` or other reports.
- Locking closed periods, a `close` command, or amount thresholds for
  telling salary from a bonus.

## Technical Approach

- **Language.** Python. The derivation is pure and belongs in
  `kohle/use_cases/payday.py`. It is given the payday history and the
  salary-account credit dates, and returns the paydays and the forecast. It
  never touches a `Session`.
- **Storage.** One additive migration adds a nullable `account_id` foreign key
  to `payday_entries`. Existing entries stay rule-only until the user runs
  `payday set --from start "<rule>" --account <name>`. The beta allows
  destructive migrations, but this feature does not need one, and nothing
  existing is reset.
- **Reads.** The credits are read from journal lines on the salary account and
  its subtree, using live rows only. Because nothing derived is stored, undo,
  redo and soft delete need no new code. The design decides whether the
  foreign key affects undo, redo or archiving of the referenced account.
- **Integration points.** `SetPayday` and `ListPaydays`, `cap_periods` and
  `next_payday` (sweep design §7–8), `sample_dates` (§10), the CLI import
  output, and the `payday` command group.
- **Dates.** A payday is the salary entry's `entry_date`. The ledger has no
  separate value date.

## Open Questions

- **The first credit and its rule date.** The interview settled that the last
  credit stands for its nearest rule date (the forecast rule). This PRD
  applies the same rule to the first credit of an entry, so that a late first
  salary (a rule date of 30 December and a credit on 2 January) does not leave
  both dates as paydays three days apart. Default: as written. Confirm.
- **Overdue on the forecast day itself.** Default: the marker shows from the
  forecast payday on, including that day before the statement is imported.
  The alternative is to show it only from the day after. Confirm.
- **`payday dates` default range.** Default: as `report budget`, `--to` today
  and `--from` 1 January of `--to`'s year. Confirm.
