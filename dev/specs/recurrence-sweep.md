# Recurrence sweep: payday as a dated rule, calendars as plugins

PRD flavor: minimal (the user is both operator and consumer). This file
replaces the brief of the same name; `git log` keeps the brief.

## Overview

For the user, a month runs from payday to the day before the next payday,
and payday depends on the employer's rule, which changes when the employer
does. Today the payday rule is written in the sampling list's `salary:`
entry and again in every spending cap. The sampling list is undated, so a
new rule moves every past salary sample. The holiday calendar is hard-wired
to Germany, including the German banks' 24/31 December closing. This sweep
makes payday one stored, dated rule. Caps and net-worth sampling refer to
it. The working-day calendar becomes an injected calendar plugin chosen by
a country-qualified code, so changing employer or country is one dated
entry.

**Decision that reverses the brief.** The brief's "a calendar plugin: not
now" is withdrawn. The user decided that public holidays and the 24/31
December rule are held by a calendar plugin, with the German calendar as the
first one. Use cases depend on a calendar interface, not on `holidays` or on
Germany. `holidays` (0.106, already a dependency) stays the data source
behind the German plugin.

## Goals

- **Payday history.** The ledger stores a dated payday history. Each entry
  has a from-date (`start` or a date), a recurrence rule and an optional
  employer name, which is only a label. One rule is in force at a time.
  - Commands: `kohle-cli payday set --from start|YYYY-MM-DD "<rule>"
    [--employer NAME]` and `kohle-cli payday list`. There is no `end`.
    Setting an entry on an existing from-date replaces it.
  - Each write is an operation group that `undo` and `redo` revert and
    re-apply, labelled after the command path.
- **Payday dates.** The paydays are, for each entry, the dates its rule
  lands on from its from-date up to the day before the next entry's
  from-date.
  - A shift uses the calendar in force on the unshifted date, as today.
  - Testable: with `last workday` from `start` and `last thu` from
    2027-02-01, January 2027's payday is 29 January (a Friday) and
    February's is 25 February.
- **Caps can follow payday.** A cap may name `payday` as its rule. Its
  periods then run from one payday to the day before the next, across
  payday-history changes. A payday-history change does not cut a period by
  itself; it only moves the next payday. Explicit rules (`day 1`,
  `workday 25`, `every 3 months from …`) stay valid for caps on another
  cycle. Testable: changing the payday rule once re-dates every `payday`
  cap's later periods and leaves a `day 1` cap unchanged.
- **The `salary` sample comes from the payday history.**
  `report net-worth-history` takes its `salary` sample on each payday, with
  the salary in (the balance at the end of that day, as today).
  - The sampling list keeps only `mid-month` and stays undated.
  - `net-worth-sampling set` refuses a `salary:` entry with a hint naming
    `kohle-cli payday set`.
  - The TUI's role cycle (all / `mid-month` / `salary`) is unchanged.
- **`last <weekday>` is a rule kind.** `last mon` … `last sun` mean the last
  such weekday of the month. Like `<nth> <weekday>`, it shifts back to a
  working day. Every parser that takes a rule accepts it: payday, caps and
  sampling. Testable: `last thu` in October 2026 (five Thursdays) lands on
  the 29th, where `4th thu` lands on the 22nd.
- **Calendar plugin.**
  - Working days are answered by a calendar plugin behind an interface. The
    recurrence code is given the calendar and never names a country or the
    `holidays` package.
  - The German plugin holds national and state public holidays (through
    `holidays`) and the 24/31 December closing. That closing applies only
    while a German code is in force.
  - The interface must also fit an exchange calendar later (for example
    XETR or XNSE through `holidays.financial_holidays`) as another
    implementation: a calendar says which days are closed, and nothing in it
    assumes pay or a state.
- **Country-qualified calendar codes.**
  - `workday-calendar` codes are ISO 3166-2 (`DE-BY`) or a country code
    alone (`DE`). The country part selects the plugin.
  - The group now means the employer's (payroll) calendar, not the user's
    residence. Its help text and the command-names table say so.
  - A code with no installed plugin, or an unknown subdivision, is refused
    with the accepted codes listed. A bare `BY` is refused with a hint to
    write `DE-BY`.
  - One ledger carries on across a move abroad, by a dated entry.
- **Docs.** `docs/reports.md` (sampling rules, the calendar section),
  `docs/budgeting.md` and `dev/docs/command-names.md` (a new `payday` row and
  the `workday-calendar` meaning) describe the new behaviour. Each is updated
  in the slice that changes that behaviour.

## Slices

Each slice ships on its own, in this order.

1. The `last <weekday>` kind.
2. The calendar plugin interface; the German plugin with the 24/31 December
   rule; ISO codes in `workday-calendar`; the destructive migration of
   calendar rows.
3. The payday history and the `payday` group; the `salary` sample taken
   from it; the sampling list reduced to `mid-month`, with its migration.
4. `payday` as a cap rule.

Slice 2 comes before slice 3 so that the first payday entries are evaluated
under the right calendar.

## Non-Goals

- Exchange calendars and skipping price fetches on non-trading days. That is
  its own brief after this sweep.
  - Exchange closing days differ from public holidays: Xetra closes on 24
    and 31 December but opens on Ascension Day and on German Unity Day.
  - A unit would later carry an exchange code beside its price-source
    binding. None of that is built here.
- Payday months in reports other than caps. Spending and the other reports
  keep calendar months.
- A balance taken on the day before payday, or a new sampling role for it.
- Two employers at once, `payday end` or gaps without pay.
- An employer payroll calendar as its own plugin.
- Calendar plugins for countries other than Germany.
- TUI changes beyond showing `payday` as a cap's rule text. Snapping ranges
  to payday periods stays deferred, as in `tui-graphs`.

## Technical Approach

- **Language.** Python. The core is pure: `kohle/use_cases/recurrence.py`
  takes a calendar lookup in place of today's `state_on` callable and stops
  calling `holidays.country_holidays("DE", …)` itself.
  `kohle/use_cases/bundesland.py` gives way to country-qualified codes.
- **Plugin discovery.** Calendar plugins are discovered like the importer
  and price plugins (the `kohle.plugins` entry points, `plugin_manager`).
  The plugin is chosen by the country part of the dated `workday-calendar`
  code in force. How the calendar is injected is left to design.
- **Storage.** A new dated table for payday entries, shaped like
  `state_entries`. `cap_entries.rule` may hold `payday`.
  `sampling_rule_lists` loses the `salary` role.
- **Migration (beta-only decision).**
  - The user allows destructive changes because the beta must finish
    anyway. The migration may reset or rewrite calendar rows, payday rows
    and the sampling list's `salary:` entry, and existing data need not be
    preserved.
  - After it, a command that needs a missing history refuses with the
    command that sets it, as today's `NoStartState` does.
  - This latitude is for this migration only and sets no precedent once
    the ledger leaves beta.
- **Missing payday history.** Reads refuse when no payday entry starts at
  `start` but one is needed: a `payday` cap, or a `salary` sample. The
  refusal names `kohle-cli payday set --from start`.

## Open Questions

- **Where the calendar is chosen.** The user said that when they "change
  location in the config, the calendar plugin to use changes accordingly in
  the config too". This PRD reads "config" as the ledger's dated
  `workday-calendar` history, as answer 4 kept it, and not the per-device
  `config.toml`: every device must compute the same paydays, and a move must
  stay dated. Confirm.
- **Fresh ledger with no payday history.** Default: `report
  net-worth-history` shows `mid-month` rows only and notes how to add
  salary rows, instead of refusing the whole report. Confirm, or make it
  refuse.
- **Other countries.** Default: only the German plugin ships, as above. A
  generic plugin over `holidays` (public holidays only, no bank customs)
  would make "any country" work at once. Is it wanted in this sweep?
