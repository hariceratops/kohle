# Make payday a first-class concept in recurrence

## Goal

For the user, a month ends on the day before the salary is credited, not on
the calendar's last day. When the salary is credited depends on the employer.
One employer pays on the last working day, another on the last Thursday of
the month, and the rule changes when the employer does. The real concept is
therefore a payday rule: it belongs to an employer and is dated. The holiday
calendar is only an input to it, because it decides which days count as
working days when a payday shifts.

kohle has most of the parts already, but they are not named as one concept.
The payday rule is written down in several places, only some of them are
dated, and the calendar is hard-wired to Germany. This sweep brings
recurrence together around the payday rule, so that changing employer or
moving country is one dated change, not a set of edits that silently rewrite
history.

It comes after the `cli-command-naming` rename, and the two are kept
separate. That rename only renames the groups: `residence-state` becomes
`workday-calendar`, and `net-worth-sampling` keeps its name. Every change to
behaviour below belongs to this sweep.

## Considerations surfaced

**The payday rule is written down more than once.** It appears in the
`salary:` entry of the sampling rule list and again in the rule of every
spending cap. Budget cap periods already run from one occurrence of their rule
to the day before the next, so "the day before payday" is already built in
there (`workday 25` "runs from payday to payday"). When the employer changes,
every cap has to be edited by hand, as well as the sampling list.

**The sampling list is not dated.** `SamplingRuleList` applies its newest
live row to the whole history. The holiday calendar (`state_entries`) and the
caps (`CapEntry`) are dated. So a new pay rule set after a change of employer
moves every salary sample from before the change.

**Sampling happens on payday, not the day before.** Net-worth history takes
its `salary` sample on the payday itself, with the salary already in (the
portfolio spec relies on this). By the user's definition the month ends the
day before. These are different balances.

**`last <weekday>` cannot be written.** The parser takes only `1st` to `4th`
for a weekday, and rejects `last thu` with a hint to use an ordinal. `4th thu`
is a different day in any month with five Thursdays, so "last Thursday of the
month" cannot be expressed today.

**The calendar is fixed to Germany in two places.** `_public_holidays` in
`kohle/use_cases/recurrence.py` calls `holidays.country_holidays("DE",
subdiv=state)`, with the country hard-coded. `is_working_day` also excludes
24 and 31 December under every calendar. That is a German banking custom, not
a public holiday, and it would put a shifted payday on the wrong day in
another country.

**Codes would need the country in them.** Stored calendar codes are bare
Bundesland codes (`BY`, `NI`). A code that includes the country, such as
`DE-BY` in ISO 3166-2 form, lets the same history cover a move abroad.
Existing rows would be rewritten, and the `start` entry stays.

**The dated calendar already gets a move right.** A shift uses the calendar
in force on the date before it is shifted, so a payday near a move date
follows the right calendar. That part needs no redesign.

**A `payday` group is the candidate.** If payday becomes a stored, dated rule,
it gets its own CLI group, `payday`, next to `workday-calendar`. It does not
go into `net-worth-sampling` or into the calendar group. `net-worth-sampling`
still describes what it is: rules with roles that pick sample dates.

## Directions considered

**A calendar plugin: not now.** The `holidays` library already covers most
countries and their regions, so going beyond Germany means storing a country
code, not loading third-party code. A plugin would only make sense for a
calendar that cannot be expressed that way, such as an employer's own payroll
calendar. It would then be a data source like the price plugins. That is not
worth designing before such a calendar exists.

**Naming the calendar after residence: dropped.** Where the user lives only
stands in for the calendar that decides when pay lands, and the two can differ
(see the open questions). That is why the group is `workday-calendar`.

## Open questions

- Should budget caps refer to one stored payday rule, so that changing
  employer is one dated entry? Or are some caps meant to run on a different
  cycle from pay, and keep a rule of their own?
- Should net-worth history take its balance on the day before payday, the
  user's month end, or on payday with the salary in, as it does today?
- Whose calendar decides a payday shift: where the employer's workplace is or
  where the user lives? For someone who commutes across a state line these
  differ even inside Germany. This is inferred and not checked.
- Is 24/31 December about the bank not crediting or about the employer not
  paying? That decides whether the exclusion belongs to a bank calendar or to
  the payday rule.
- After a move abroad, does the user carry on in the same ledger or start a
  new one? A new ledger makes dated history across countries mostly moot.
