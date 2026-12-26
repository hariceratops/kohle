# Undo and redo

Each command that changes the ledger is recorded as one group, which
`kohle-cli history` shows (see
[Recording entries](recording-entries.md)). `undo` reverts a whole group, so
that reports read as if the command had never run, and `redo` puts it back.

Every command that changes the ledger can be undone, and so can the groups that
did nothing but replace values:

- `kohle-cli spending-cap set`, `kohle-cli spending-cap end`, `kohle-cli workday-calendar set`, `kohle-cli net-worth-sampling set`,
  `kohle-cli setting set`, `kohle-cli price set-source` and `kohle-cli price fetch`;
- `kohle-cli account add`, `kohle-cli unit add` and `kohle-cli split-group add`;
- `kohle-cli account set-iban` (see
  [Accounts and units](accounts-and-units.md#changing-an-iban));
- `kohle-cli account move` (see
  [Accounts and units](accounts-and-units.md#moving-an-account));
- `kohle-cli account rename` and `kohle-cli unit rename` (see
  [Accounts and units](accounts-and-units.md#fixing-a-mistyped-account) and
  [Renaming a unit](accounts-and-units.md#renaming-a-unit));
- `kohle-cli split-group rename` (see
  [People and splitting](people-and-splitting.md#renaming-a-group));
- `kohle-cli classification-rules load` and `kohle-cli classification-rules edit`, whether they added, retired or reordered
  rules;
- `record` and `record-split`, with their lines (see
  [Recording entries](recording-entries.md#undoing-a-mistaken-entry));
- `kohle-cli ledger-entries set-description` (see
  [Recording entries](recording-entries.md#changing-a-description));
- `kohle-cli import`, with its entries and their classification records (see
  [Import and classification](import-and-classification.md#undoing-an-import));
- `kohle-cli classification-rules run` and the corrections `kohle-cli ledger-entries reclassify`, `kohle-cli transfer join`,
  `kohle-cli transfer unjoin`, `kohle-cli remittance complete` and `kohle-cli remittance uncomplete` (see
  [Import and classification](import-and-classification.md#correct-or-undo));
- `kohle-cli ledger-entries split` and `kohle-cli ledger-entries unsplit` (see
  [People and splitting](people-and-splitting.md#correct-or-undo)).

Two kinds of group are never undone: the one `init` wrote, and any group
recorded before undo existed.

Nothing is erased from the ledger file. A row that a reverted command had added
is marked deleted: no report reads it, and the same close, state date, cap date,
setting, price source, account name, unit or split group name can be entered
again.

Closes already fetched through a price source stay when its `kohle-cli price set-source`
is undone. Undo the `kohle-cli price fetch` runs as well to remove them.

## Undo and redo

`undo` takes the newest change that is still in effect, and `redo` takes the
newest undo. Here a cap is raised, the raise is undone and then redone:

```console
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 2
$ kohle-cli spending-cap set Groceries 200 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 200.00, day 1
$ kohle-cli spending-cap set Groceries 250 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 250.00, day 1
$ kohle-cli undo
Undid group 4: spending-cap set Groceries 250 from 2026-01-01
$ kohle-cli spending-cap list
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  200.00  day 1
$ kohle-cli redo
Redid group 4: spending-cap set Groceries 250 from 2026-01-01
$ kohle-cli spending-cap list
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  250.00  day 1
$ kohle-cli history
  group  time              label                                                   undo          change
-------  ----------------  ------------------------------------------------------  ------------  -------------------------------
      6  2026-06-17 09:00  redo 4: spending-cap set Groceries 250 from 2026-01-01                cap_entries 1: amount 200 → 250
      5  2026-06-17 09:00  undo 4: spending-cap set Groceries 250 from 2026-01-01  undone by 6   cap_entries 1: amount 250 → 200
      4  2026-06-17 09:00  spending-cap set Groceries 250 from 2026-01-01                        cap_entries 1: amount 200 → 250
      3  2026-06-17 09:00  spending-cap set Groceries 200 from 2026-01-01                        cap_entries 1 created
      2  2026-06-17 09:00  account add Groceries                                                 accounts 2 created
      1  2026-06-17 09:00  init                                                    not undoable  calendar_entries 1 created
```

An undo or a redo is a group of its own, so nothing is erased from the trail.
The `undo` column names the group that reverted another one and is still in
effect. A new command does not clear what can be redone.

Either command changes everything its group changed, or nothing at all. A
refusal writes nothing and adds no group.

## Naming a group

`undo GROUP` reverts any group still in effect, by its number in
`kohle-cli history`. It is refused when a later change that is still in effect
touched the same rows, and the message names the groups in the way. Undo those
first, newest first. Nothing is undone for you.

A bare `undo` never skips a change it cannot revert in order to reach an older
one: it says why it stopped. Below, the second to last `undo` reaches the group
that added the account, which nothing uses any longer:

```console
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 2
$ kohle-cli spending-cap set Groceries 200 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 200.00, day 1
$ kohle-cli spending-cap set Groceries 250 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 250.00, day 1
$ kohle-cli spending-cap set Groceries 300 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 300.00, day 1
$ kohle-cli undo 4
Error: Cannot undo group 4 (spending-cap set Groceries 250 from 2026-01-01): group 5 (spending-cap set Groceries 300 from 2026-01-01) changed the same rows later. Undo 5 first.
$ kohle-cli undo 5
Undid group 5: spending-cap set Groceries 300 from 2026-01-01
$ kohle-cli undo 4
Undid group 4: spending-cap set Groceries 250 from 2026-01-01
$ kohle-cli spending-cap list
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  200.00  day 1
$ kohle-cli undo 4
Error: Group 4 is already undone by group 7; redo, or undo 7
$ kohle-cli undo
Undid group 3: spending-cap set Groceries 200 from 2026-01-01
$ kohle-cli undo
Undid group 2: account add Groceries
$ kohle-cli undo
Error: Group 1 (init) cannot be undone
$ kohle-cli redo
Redid group 2: account add Groceries
```

`redo` is refused in the same way when a later change touched the rows it would
write. Undoing an undo, by its group number, is the same as redoing it.

## When something still uses it

Undoing a command that added an account, a unit, a split group or a rule is
refused while a change still in effect uses it, such as a cap on the account.
The message names the group, which you undo first:

```console
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 2
$ kohle-cli spending-cap set Groceries 200 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 200.00, day 1
$ kohle-cli undo 2
Error: Cannot undo group 2 (account add Groceries): what it created is still used by group 3 (spending-cap set Groceries 200 from 2026-01-01). Undo 3 first.
$ kohle-cli undo 3
Undid group 3: spending-cap set Groceries 200 from 2026-01-01
$ kohle-cli undo 2
Undid group 2: account add Groceries
```

The same holds the other way round. A change cannot be put back while it would
use something whose creation was undone, because the account or unit it names
is gone. Name the undo of the account to bring it back first; the message says
which group that is.

A rule that a command retired is different. Classified lines keep pointing at
the rule they matched, so undoing the retirement, or redoing it, is not blocked
by them.

## When something has taken its place

`redo` is also refused when something added since holds the place of a row it
would bring back, such as a cap for the same account and date. Undo the group
that added it. To then redo the first change, name its undo group: a bare `redo`
would bring back what you have just undone, which is now the newest undo.

```console
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 2
$ kohle-cli spending-cap set Groceries 200 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 200.00, day 1
$ kohle-cli undo
Undid group 3: spending-cap set Groceries 200 from 2026-01-01
$ kohle-cli spending-cap set Groceries 220 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 220.00, day 1
$ kohle-cli redo
Error: Cannot redo group 3 (spending-cap set Groceries 200 from 2026-01-01): a row from group 5 (spending-cap set Groceries 220 from 2026-01-01) holds the same unique key. Undo 5 first.
$ kohle-cli undo 5
Undid group 5: spending-cap set Groceries 220 from 2026-01-01
$ kohle-cli undo 4
Redid group 3: spending-cap set Groceries 200 from 2026-01-01
$ kohle-cli spending-cap list
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  200.00  day 1
```

## Rows created on first use

Some rows are not added by a command of their own but by the first command that
needs them. The first `record` creates the unit `EUR`, the first import creates
the two unclassified accounts, and the first remittance creates `Pending
Remittances`. That group created them, so undoing it would remove them, and
that is refused while a later change still uses them: even an import into
another account posts to the same unclassified accounts. Once that group is
undone, a later one that used them cannot be redone, because they are gone;
running its command again creates them afresh.

For recording this is what makes the first `record` wait for the entries after it:
undo those first, newest first. The same holds for the first import: it can be
undone once no later import or entry posts to the unclassified accounts.

## When later entries depend on it

Undoing an entry that buys units is refused while a later entry sells them, and
undoing a sale is allowed. After the change kohle replays the lots of every
holding, which is what the reports do, and it refuses when that replay would
fail. The message names the later group, which you undo first. The same check
refuses a redo that would bring back a sale the lots no longer cover; that
message names no other group, because there is nothing else to undo. See
[Recording entries](recording-entries.md#undoing-a-mistaken-entry) for an
example.

## When the tree would break

An undo or a redo can bring something back, or move an account back, into a
ledger that has changed around it. It is refused when that would leave any of
these:

- postings on an account that has sub-accounts;
- a rule in effect that sends lines to an account that has sub-accounts;
- a sub-account under `Unclassified Expense`, `Unclassified Income` or
  `Pending Remittances`;
- an account inside its own sub-accounts;
- two accounts whose IBANs are the same apart from spaces and letter case.

This holds for every kind of change. The message gives the reason and names the
groups in the way, if any, and nothing is written. Only what the undo or redo
brings back or moves is checked, so something already wrong elsewhere in the
ledger does not stop it.

Here an entry is recorded to Groceries and undone, and Groceries then gets a
sub-account. The redo would put the entry back on an account that can no longer
hold it:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 3
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceries
Recorded 80 EUR: credited Checking, debited Groceries
$ kohle-cli undo
Undid group 4: record 2026-03-05 Corner shop 80
$ kohle-cli account add Bakery --parent Groceries
Added account Bakery (expense) with id 4
$ kohle-cli redo
Error: Cannot redo group 4 (record 2026-03-05 Corner shop 80): Account 'Groceries' has sub-accounts and cannot hold postings, because of group 6 (account add Bakery). Undo 6 first.
```

Likewise, an account whose IBAN was entered again, spelled differently, after
its `kohle-cli account add` was undone cannot be brought back:

```console
$ kohle-cli account add Savings --type asset --iban "DE89 3704 0044 0532 0130 00"
Added account Savings (asset) with id 2
$ kohle-cli undo
Undid group 2: account add Savings
$ kohle-cli account add Spare --type asset --iban DE89370400440532013000
Added account Spare (asset) with id 3
$ kohle-cli redo
Error: Cannot redo group 2 (account add Savings): IBAN DE89 3704 0044 0532 0130 00 already exists as DE89370400440532013000 on Spare, because of group 4 (account add Spare). Undo 4 first.
```

## What cannot be undone

- `init` and `migrate`.
- Groups recorded before kohle kept the values an update replaced.
  `kohle-cli history` marks them, and `init`'s group, `not undoable`.

`undo` and `redo` write to the ledger, so a reader device refuses them (see
[Several devices](several-devices.md)).
