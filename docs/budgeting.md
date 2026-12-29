# Budgeting

Caps are estimates of what an expense account should cost over a period, and
`kohle-cli report budget` compares them with what was spent. A deviation is information, not an
error: nothing blocks an entry or a purchase. Caps are stored in the ledger as
data and travel with snapshots (see [Several devices](several-devices.md)), so
they are never a setting of one device.

The examples use fictional accounts. `Checking` pays for `Groceries`,
`Restaurants` and `Internet`, and for `Fitness`, which never gets a cap. The
bank statement is `statement.csv`, shipped with these docs and imported as
described on [Import and classification](import-and-classification.md). Today
is 17 June 2026 throughout.

## Caps

A cap is an amount in euros plus a recurrence. The recurrence is written in the
same rule vocabulary as `kohle-cli net-worth-sampling set`, which is listed under
[Sampling rules](reports.md#sampling-rules), and it defines the cap's period:
`day 1` gives calendar months. An
`every N months from DATE` rule gives periods of N months in step with the date.
`last day` is accepted but would start each period on the last day of a month,
which is rarely what you want.

The rule `payday` runs each period from one [payday](#payday) to the day before the next, so
`kohle-cli spending-cap set Restaurants 150 payday --from 2026-01-25` follows whatever payday rule is
in force. Changing employer is then one dated `payday set` entry, which moves the later periods of
every `payday` cap and leaves a `day 1` cap alone. A payday change does not cut a running period;
only the next boundary moves. `report budget` refuses a `payday` cap while no payday is recorded
from `start`, naming `kohle-cli payday set --from start`. Explicit rules such as `day 1`,
`workday 25` and `every 3 months from DATE` stay valid, and `workday 25` is a payday only if you
say so with a rule of its own.

When a payday has a [salary account](#the-salary-credit-sets-the-payday), a `payday` cap follows the
observed paydays: a period runs from one salary credit to the day before the next, and rule dates
fill in where no credit has been seen. The running period ends the day before the forecast payday,
so `report budget` shows `partial day 12 of 31` as it does without an account. From the forecast
day on, while no credit has arrived, the period runs through today and its note ends with
`salary overdue since <forecast date>`, for example `partial day 21 of 21, salary overdue since
2026-06-15`. The marker shows on the forecast day itself, before that day's statement is imported,
and a forecast date never becomes a payday by passing: the period closes only on a credit (or a rule
date of a later entry), and importing the statement closes it and clears the marker. The marker
appears in `report budget` only; `report spending` keeps calendar months.

Any expense account, leaf or parent, may be capped, and a cap on a parent
covers its whole subtree. Caps on a parent and a child are checked
independently and need not add up. A total cap is a parent account you create
and cap. Income, asset and liability accounts, People accounts and
`Unclassified Expense` are refused: that account has its own row in the report.
An amount is 0 or more, and 0 makes any spending an overshoot.

`kohle-cli spending-cap set ACCOUNT AMOUNT RULE --from DATE` sets a cap, `kohle-cli spending-cap end ACCOUNT --from
DATE` records "no cap" from a date, and `kohle-cli spending-cap list` shows every account's full
history. The history is sorted by account name and then oldest first, and an
`kohle-cli spending-cap end` entry shows `-` and `no cap`. An invalid account, amount, rule or date
writes nothing, and the error names the bad part and lists the valid choices.
Each change is one group in `kohle-cli history`, and replacing an entry shows the
amount or rule before and after.

A negative amount has to follow `--` so it is not read as an option, and
`--from` must then come before the `--`:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 3
$ kohle-cli account add Restaurants --type expense
Added account Restaurants (expense) with id 4
$ kohle-cli account add Internet --type expense
Added account Internet (expense) with id 5
$ kohle-cli import kohle-deutsche-bank Checking statement.csv
Import succeeded, 9 entries imported
$ kohle-cli spending-cap set Groceries 300 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 300.00, day 1
$ kohle-cli spending-cap set Groceries 400 "day 1" --from 2026-03-10
Set cap on Groceries from 2026-03-10: 400.00, day 1
$ kohle-cli spending-cap set Restaurants 150 "workday 25" --from 2026-01-01
Set cap on Restaurants from 2026-01-01: 150.00, workday 25
$ kohle-cli spending-cap set Internet 39.90 "every 3 months from 2026-01-15" --from 2026-01-01
Set cap on Internet from 2026-01-01: 39.90, every 3 months from 2026-01-15
$ kohle-cli spending-cap end Restaurants --from 2026-06-01
Ended cap on Restaurants from 2026-06-01
$ kohle-cli spending-cap list
account      from           cap  rule
-----------  ----------  ------  ------------------------------
Groceries    2026-01-01  300.00  day 1
Groceries    2026-03-10  400.00  day 1
Internet     2026-01-01   39.90  every 3 months from 2026-01-15
Restaurants  2026-01-01  150.00  workday 25
Restaurants  2026-06-01    -     no cap
$ kohle-cli spending-cap set Checking 100 "day 1" --from 2026-01-01
Error: cannot cap 'Checking': it is an asset account; accounts that can be capped: Groceries, Internet, Restaurants
$ kohle-cli spending-cap set "Unclassified Expense" 100 "day 1" --from 2026-01-01
Error: cannot cap 'Unclassified Expense': it has its own row in budget; accounts that can be capped: Groceries, Internet, Restaurants
$ kohle-cli spending-cap set Groceries 100 "day 40" --from 2026-01-01
Error: invalid rule 'day 40'; expected day N with N from 1 to 31
$ kohle-cli spending-cap end Internet --from 2025-12-01
Error: Internet has no cap in force on 2025-12-01; `kohle-cli spending-cap list` shows its history
$ kohle-cli spending-cap set Groceries --from 2026-01-01 -- -5 "day 1"
Error: invalid cap amount -5; expected a number of 0 or more
```

## Effective dating

Caps are an effective-dated history per account. `--from` is required, takes a
date only (there is no `start` here, unlike `kohle-cli workday-calendar set`) and may be in the
future. An account has one entry in force at a time. Repeating a date replaces
that entry, which is how you correct a wrong amount or rule. A `kohle-cli spending-cap set` or
`kohle-cli spending-cap end` run with the wrong date is removed with `undo` (see
[Undo and redo](undo.md)) and run again with the right one. `kohle-cli spending-cap end` is refused
when the account has no cap in force on that date, as the `kohle-cli spending-cap end` error above
shows.

## Payday

Payday is one stored, dated rule. `kohle-cli payday set --from start|YYYY-MM-DD "<rule>"` records
the rule payday follows from a date, written in the same
[rule vocabulary](reports.md#sampling-rules) as a cap, and `--employer NAME` adds a label that
changes nothing. There is no `end`: an entry runs until the next entry starts, so changing employer
is one more dated entry. Setting a date that already has an entry replaces it, employer and account
included, so an omitted `--employer` or `--account` clears the stored one. `kohle-cli payday list`
shows the history, oldest first, with the salary account or `-`.

A payday of an entry is a date its rule lands on from its own date up to the day before the next
entry's date. A shifting rule moves back to a working day under the
[workday calendar](reports.md#workday-calendar) in force on the unshifted date. With
`last workday` from `start` and `last thu` from 1 February 2027, January 2027's payday is Friday
29 January and February's is 25 February.

```console
$ kohle-cli payday set --from start "last workday"
Set payday from start: last workday
$ kohle-cli payday set --from 2027-02-01 "last thu" --employer "Acme GmbH"
Set payday from 2027-02-01: last thu, employer Acme GmbH
$ kohle-cli payday list
from        rule          employer    account
----------  ------------  ----------  ---------
start       last workday  -           -
2027-02-01  last thu      Acme GmbH   -
```

Each write is an operation group labelled after the command, for example
`payday set start last workday`, and `undo` and `redo` revert and re-apply it (see
[Undo and redo](undo.md)).

### The salary credit sets the payday

The rule forecasts; the salary that was actually paid decides. `--account ACCOUNT` names the
income account your salary is credited to, and it is stored on the dated entry, not in the
per-device `config.toml`. The account must exist and be an income account other than
`Unclassified Income`: classify the salary to an income account of its own first. A parent account
is allowed and its whole subtree counts, so name the account that receives salary only, not a
parent that also holds a bonus.

Within an entry that has an account, every date on which that account (or its subtree) is credited
is an observed payday, read from the live journal on every read; nothing is stored. A debit never
makes a payday, and two credits on one day count once. Because a reclassification is a reversing
pair dated the original entry's date, a credit moved from `Salary` to `Bonus` stops being a payday,
and one still in `Unclassified Income` is not observed yet.

Each credit stands for the rule date nearest to it, on either side (the earlier one when two are
equally near). The first credit's date ends the fallback: rule dates before it are paydays, from
then on only credits are, and a month with no credit is not filled in. Rule dates after the last
credit's are forecasts, not paydays. An entry with no account, or with an account but no credit in
its span, follows its rule alone. With `last workday` and calendar `DE-BY`, a credit on 22 December
2026 stands for 30 December, and the next forecast is 29 January 2027, not 31 December.

`kohle-cli payday dates [--from YYYY-MM-DD] [--to YYYY-MM-DD]` lists each payday with its source
(`observed`, `rule` or `forecast`) and the rule date it stands for. `--to` defaults to today and
`--from` to 1 January of `--to`'s year, and `--to` cannot be after today. A range that reaches today
ends with the next expected date, as a `forecast`, which is overdue once it has passed with no
credit.

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Salary --type income
Added account Salary (income) with id 3
$ kohle-cli payday set --from start "last workday" --account Salary
Set payday from start: last workday, account Salary
$ kohle-cli record 2026-04-28 "Salary April" 2600 --from Salary --to Checking
Recorded 2600 EUR: credited Salary, debited Checking
$ kohle-cli record 2026-05-28 "Salary May" 2600 --from Salary --to Checking
Recorded 2600 EUR: credited Salary, debited Checking
$ kohle-cli payday dates --from 2026-03-01 --to 2026-06-17
date        source    stands for
----------  --------  ------------
2026-03-31  rule      2026-03-31
2026-04-28  observed  2026-04-30
2026-05-28  observed  2026-05-29
2026-06-30  forecast  2026-06-30
```

An import is how a month is closed. When it brings in a salary credit that is a new observed
payday, it prints one extra line per such date, ascending, after its usual one: the payday, the
account, and the period that ends the day before it. An import with no such credit prints nothing
extra, a credit on a date that is already a payday prints nothing, and there is no `close` command.
A closed period is not locked: a late import, an edit or a reclassification inside it is allowed and
the periods are recomputed. A credit that rules leave in `Unclassified Income` is not observed yet,
so its import prints no line, and neither does the later `ledger-entries reclassify`.

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Rent --type expense
Added account Rent (expense) with id 3
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 4
$ kohle-cli account add Salary --type income
Added account Salary (income) with id 5
$ kohle-cli classification-rules load rules.toml --yes
3 added, 0 retired, 0 reordered, 0 note changed, 0 unchanged
  rule 1 (new) -> Rent { iban = "DE02120300000000202051", amount = { min = 400, max = 1500 }, direction = "out" }
  rule 2 (new) -> Groceries { any_field = "FRISCHMARKT|KORNLADEN" }
  rule 3 (new) -> Salary { counterparty = "Beispiel Software", direction = "in" }
Applied: 3 added, 0 retired, 0 reordered, 0 note changed, 0 unchanged
$ kohle-cli payday set --from start "last workday" --account Salary
Set payday from start: last workday, account Salary
$ kohle-cli import kohle-deutsche-bank Checking statement.csv
Import succeeded, 9 entries imported
Payday 2026-04-28 (Salary): period 2026-03-31 – 2026-04-27 closed
Payday 2026-05-28 (Salary): period 2026-04-28 – 2026-05-27 closed
$ kohle-cli import kohle-deutsche-bank Checking statement.csv
Import succeeded, 0 entries imported
```

## Periods

A period runs from one occurrence of the cap's rule to the day before the next.
The shifting kinds (`workday N`, `<nth> <weekday>`, `last <weekday>`, `2nd last <weekday>` and `last workday`) move
under the workday calendar in force, see [Workday calendar](reports.md#workday-calendar).
That calendar is your employer's (payroll) calendar, which decides when pay lands, and not
the place you live in.
`kohle-cli report budget` refuses and points to `kohle-cli workday-calendar set --from start <code>` when a cap uses
one and the ledger has no `start` entry. A ledger made with `init` always has
one, and caps using only the other kinds work without it.

An entry taking effect at D cuts: it ends the running period on D-1 and starts a
new one at D, which ends the day before the new rule's next occurrence after D.
A cap's first period starts at its D the same way. A period cut short by D, or
one that starts off an occurrence of the rule, is marked `short`, and its cap is
not prorated. In the first report below the Groceries history from the `kohle-cli spending-cap list`
output above gives a March of 1 to 9 March (short, cap 300) and 10 to 31 March
(short, cap 400), and then a full April at 400. `Internet` shows the other kind:
its rule falls on the 15th of January, April, July and October, so its first
period is 1 to 14 January, short, and every later one runs from the 15th.

An entry that falls on an occurrence of the running rule is not a cut, and an
entry identical to the one before it (the same amount and rule, or two
`kohle-cli spending-cap end` entries) is listed but cuts nothing.

Here the raise was meant to start on 1 March, not on 10 March. `undo 5` names
the group that set it, whose number `kohle-cli history` shows, and once the cap is
set at the right date March is one period:

```console
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 2
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 3
$ kohle-cli spending-cap set Groceries 300 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 300.00, day 1
$ kohle-cli spending-cap set Groceries 400 "day 1" --from 2026-03-10
Set cap on Groceries from 2026-03-10: 400.00, day 1
$ kohle-cli record 2026-03-04 "Weekly shop" 112 --from Checking --to Groceries
Recorded 112 EUR: credited Checking, debited Groceries
$ kohle-cli record 2026-03-20 "Weekly shop" 289.90 --from Checking --to Groceries
Recorded 289.90 EUR: credited Checking, debited Groceries
$ kohle-cli report budget --from 2026-03-01 --to 2026-04-30
account               from        to             cap    spent    over/under  note
--------------------  ----------  ----------  ------  -------  ------------  ------
Groceries             2026-03-01  2026-03-09  300.00   112.00       -188.00  short
Groceries             2026-03-10  2026-03-31  400.00   289.90       -110.10  short
Groceries             2026-04-01  2026-04-30  400.00     0.00       -400.00  -
Unclassified Expense  2026-03-01  2026-04-30    -        0.00          -     -
(uncapped)            2026-03-01  2026-04-30    -        0.00          -     -
$ kohle-cli undo 5
Undid group 5: spending-cap set Groceries 400 from 2026-03-10
$ kohle-cli spending-cap set Groceries 400 "day 1" --from 2026-03-01
Set cap on Groceries from 2026-03-01: 400.00, day 1
$ kohle-cli spending-cap list
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  300.00  day 1
Groceries  2026-03-01  400.00  day 1
$ kohle-cli report budget --from 2026-03-01 --to 2026-04-30
account               from        to             cap    spent    over/under  note
--------------------  ----------  ----------  ------  -------  ------------  ------
Groceries             2026-03-01  2026-03-31  400.00   401.90          1.90  over
Groceries             2026-04-01  2026-04-30  400.00     0.00       -400.00  -
Unclassified Expense  2026-03-01  2026-04-30    -        0.00          -     -
(uncapped)            2026-03-01  2026-04-30    -        0.00          -     -
```

Months-based rules clamp to the length of each month without drifting:
`every 1 months from 2026-01-31` gives 31 January to 27 February, then 28
February to 30 March, then 31 March to 29 April.

## The budget report

`kohle-cli report budget` prints one row per period of every cap that overlaps the range, then
two rows for the spending that no cap covers. `--to` defaults to today and may
not be after it, and `--from` defaults to 1 January of `--to`'s year and may not
be after `--to`. Both are usage errors otherwise. Every period that overlaps the
range is shown whole, with all its spending, and is not clipped to the range.
Periods starting after today are not shown. Rows come by account, then period
start. To see spending per category without caps, use
[`kohle-cli report spending`](reports.md#spending).

The session below adds spending to the caps above: groceries, a refund, two
restaurant meals, a gym fee that no cap covers, and the unclassified lines from
the imported statement. The ranges in the second and third reports are narrower
than the periods they show, so those periods come out whole all the same:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 3
$ kohle-cli account add Restaurants --type expense
Added account Restaurants (expense) with id 4
$ kohle-cli account add Internet --type expense
Added account Internet (expense) with id 5
$ kohle-cli account add Fitness --type expense
Added account Fitness (expense) with id 6
$ kohle-cli import kohle-deutsche-bank Checking statement.csv
Import succeeded, 9 entries imported
$ kohle-cli spending-cap set Groceries 300 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 300.00, day 1
$ kohle-cli spending-cap set Groceries 400 "day 1" --from 2026-03-10
Set cap on Groceries from 2026-03-10: 400.00, day 1
$ kohle-cli spending-cap set Restaurants 150 "workday 25" --from 2026-01-01
Set cap on Restaurants from 2026-01-01: 150.00, workday 25
$ kohle-cli spending-cap set Internet 39.90 "every 3 months from 2026-01-15" --from 2026-01-01
Set cap on Internet from 2026-01-01: 39.90, every 3 months from 2026-01-15
$ kohle-cli spending-cap end Restaurants --from 2026-06-01
Ended cap on Restaurants from 2026-06-01
$ kohle-cli record 2026-01-10 "Weekly shop" 320.50 --from Checking --to Groceries
Recorded 320.50 EUR: credited Checking, debited Groceries
$ kohle-cli record 2026-03-04 "Weekly shop" 112 --from Checking --to Groceries
Recorded 112 EUR: credited Checking, debited Groceries
$ kohle-cli record 2026-03-20 "Weekly shop" 289.90 --from Checking --to Groceries
Recorded 289.90 EUR: credited Checking, debited Groceries
$ kohle-cli record 2026-04-14 "Returned goods" 15 --from Groceries --to Checking
Recorded 15 EUR: credited Groceries, debited Checking
$ kohle-cli record 2026-06-05 "Weekly shop" 150 --from Checking --to Groceries
Recorded 150 EUR: credited Checking, debited Groceries
$ kohle-cli record 2026-06-12 "Weekly shop" 80 --from Checking --to Groceries
Recorded 80 EUR: credited Checking, debited Groceries
$ kohle-cli record 2026-02-20 "Dinner out" 170 --from Checking --to Restaurants
Recorded 170 EUR: credited Checking, debited Restaurants
$ kohle-cli record 2026-05-10 "Lunch out" 60 --from Checking --to Restaurants
Recorded 60 EUR: credited Checking, debited Restaurants
$ kohle-cli record 2026-01-20 "Internet bill" 39.90 --from Checking --to Internet
Recorded 39.90 EUR: credited Checking, debited Internet
$ kohle-cli record 2026-06-02 "Gym" 30 --from Checking --to Fitness
Recorded 30 EUR: credited Checking, debited Fitness
$ kohle-cli report budget
account               from        to             cap    spent    over/under  note
--------------------  ----------  ----------  ------  -------  ------------  --------------------
Groceries             2026-01-01  2026-01-31  300.00   320.50         20.50  over
Groceries             2026-02-01  2026-02-28  300.00     0.00       -300.00  -
Groceries             2026-03-01  2026-03-09  300.00   112.00       -188.00  short
Groceries             2026-03-10  2026-03-31  400.00   289.90       -110.10  short
Groceries             2026-04-01  2026-04-30  400.00   -15.00       -415.00  -
Groceries             2026-05-01  2026-05-31  400.00     0.00       -400.00  -
Groceries             2026-06-01  2026-06-30  400.00   230.00       -170.00  partial day 17 of 30
Internet              2026-01-01  2026-01-14   39.90     0.00        -39.90  short
Internet              2026-01-15  2026-04-14   39.90    39.90          0.00  -
Internet              2026-04-15  2026-07-14   39.90     0.00        -39.90  partial day 64 of 91
Restaurants           2026-01-01  2026-01-22  150.00     0.00       -150.00  short
Restaurants           2026-01-23  2026-02-24  150.00   170.00         20.00  over
Restaurants           2026-02-25  2026-03-24  150.00     0.00       -150.00  -
Restaurants           2026-03-25  2026-04-23  150.00     0.00       -150.00  -
Restaurants           2026-04-24  2026-05-21  150.00    60.00        -90.00  -
Restaurants           2026-05-22  2026-05-31  150.00     0.00       -150.00  short
Unclassified Expense  2026-01-01  2026-06-17    -     1989.05          -     -
(uncapped)            2026-01-01  2026-06-17    -       30.00          -     -
$ kohle-cli report budget --from 2026-03-01 --to 2026-04-30
account               from        to             cap    spent    over/under  note
--------------------  ----------  ----------  ------  -------  ------------  --------------------
Groceries             2026-03-01  2026-03-09  300.00   112.00       -188.00  short
Groceries             2026-03-10  2026-03-31  400.00   289.90       -110.10  short
Groceries             2026-04-01  2026-04-30  400.00   -15.00       -415.00  -
Internet              2026-01-15  2026-04-14   39.90    39.90          0.00  -
Internet              2026-04-15  2026-07-14   39.90     0.00        -39.90  partial day 64 of 91
Restaurants           2026-02-25  2026-03-24  150.00     0.00       -150.00  -
Restaurants           2026-03-25  2026-04-23  150.00     0.00       -150.00  -
Restaurants           2026-04-24  2026-05-21  150.00    60.00        -90.00  -
Unclassified Expense  2026-03-01  2026-04-30    -     1024.05          -     -
(uncapped)            2026-03-01  2026-04-30    -        0.00          -     -
$ kohle-cli report budget --from 2026-06-10 --to 2026-06-17
account               from        to             cap    spent    over/under  note
--------------------  ----------  ----------  ------  -------  ------------  --------------------
Groceries             2026-06-01  2026-06-30  400.00   230.00       -170.00  partial day 17 of 30
Internet              2026-04-15  2026-07-14   39.90     0.00        -39.90  partial day 64 of 91
Unclassified Expense  2026-06-10  2026-06-17    -        0.00          -     -
(uncapped)            2026-06-10  2026-06-17    -        0.00          -     -
$ kohle-cli report budget --to 2026-06-18
Usage: kohle-cli report budget [OPTIONS]
Try 'kohle-cli report budget --help' for help.

Error: Invalid value for --to: 2026-06-18 is after today
$ kohle-cli report budget --from 2026-07-01
Usage: kohle-cli report budget [OPTIONS]
Try 'kohle-cli report budget --help' for help.

Error: Invalid value for --from: 2026-07-01 is after the last date 2026-06-17
```

The columns are:

- `spent` is net: debits minus credits on the capped account and its subtree
  for lines dated in the period, at the value each line recorded. A refund
  reduces it, so a period can come out negative, as April does. An expense
  split leaves only your own share (see
  [People and splitting](people-and-splitting.md)).
- `over/under` is `spent` minus `cap`, so positive is an overshoot and negative
  an undershoot. There is no `+` sign.
- `note` lists `over` (spent above the cap), `short`, and for the period that
  contains today `partial day N of M`, with today counted. They are joined by
  `, `, and `-` means none.

The two last rows always print, even at 0.00, so spending cannot hide. The
`Unclassified Expense` row is the spending on that account over the whole range,
which is the queue that `kohle-cli ledger-entries list-unclassified` shows. The `(uncapped)` row is the
spending over the whole range on lines whose account had no cap in force, on
itself or on any ancestor, on the line's date. `Unclassified Expense` is left
out of it. Here that is the gym fee, and with no caps at all these two are the
only rows.

There is no rollover: each period stands alone. A line counts toward every
capped ancestor, so a line on a child of a capped parent counts toward the
parent's cap and not toward `(uncapped)`.

`kohle-cli report budget` is a pure read. It records no operation and reads no prices.
