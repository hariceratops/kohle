# Undo and redo

Each command that changes the ledger is recorded as one group, which
`list-operations` shows (see
[Recording entries](recording-entries.md)). `undo` reverts a whole group, so
that reports read as if the command had never run, and `redo` puts it back.

So far these can be undone:

- `set-cap`, `end-cap`, `move-state`, `set-sampling-rules`, `set-setting`,
  `set-price-source` and `fetch-prices`;
- any other group that did nothing but replace values, such as changing only a
  rule's priority or note.

A group that added an account, a unit, a split group or a rule, or that
recorded, imported or corrected entries, is refused with a message saying that
undo does not cover it yet.

Nothing is erased from the ledger file. A row that a reverted command had added
is marked deleted: no report reads it, and the same close, state date, cap date,
setting or price source can be entered again.

Closes already fetched through a price source stay when its `set-price-source`
is undone. Undo the `fetch-prices` runs as well to remove them.

## Undo and redo

`undo` takes the newest change that is still in effect, and `redo` takes the
newest undo. Here a cap is raised, the raise is undone and then redone:

```console
$ kohle-cli add-account Groceries --type expense
Added account Groceries (expense) with id 2
$ kohle-cli set-cap Groceries 200 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 200.00, day 1
$ kohle-cli set-cap Groceries 250 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 250.00, day 1
$ kohle-cli undo
Undid group 4: set-cap Groceries 250 from 2026-01-01
$ kohle-cli list-caps
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  200.00  day 1
$ kohle-cli redo
Redid group 4: set-cap Groceries 250 from 2026-01-01
$ kohle-cli list-caps
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  250.00  day 1
$ kohle-cli list-operations
  group  time              label                                          undo          change
-------  ----------------  ---------------------------------------------  ------------  -------------------------------
      6  2026-06-17 09:00  redo 4: set-cap Groceries 250 from 2026-01-01                cap_entries 1: amount 200 → 250
      5  2026-06-17 09:00  undo 4: set-cap Groceries 250 from 2026-01-01  undone by 6   cap_entries 1: amount 250 → 200
      4  2026-06-17 09:00  set-cap Groceries 250 from 2026-01-01                        cap_entries 1: amount 200 → 250
      3  2026-06-17 09:00  set-cap Groceries 200 from 2026-01-01                        cap_entries 1 created
      2  2026-06-17 09:00  add-account Groceries                                        accounts 2 created
      1  2026-06-17 09:00  init                                           not undoable  state_entries 1 created
```

An undo or a redo is a group of its own, so nothing is erased from the trail.
The `undo` column names the group that reverted another one and is still in
effect. A new command does not clear what can be redone.

Either command changes everything its group changed, or nothing at all. A
refusal writes nothing and adds no group.

## Naming a group

`undo GROUP` reverts any group still in effect, by its number in
`list-operations`. It is refused when a later change that is still in effect
touched the same rows, and the message names the groups in the way. Undo those
first, newest first. Nothing is undone for you.

A bare `undo` never skips a change it cannot revert in order to reach an older
one: it says why it stopped. Below, the second to last `undo` reaches the group
that added the account:

```console
$ kohle-cli add-account Groceries --type expense
Added account Groceries (expense) with id 2
$ kohle-cli set-cap Groceries 200 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 200.00, day 1
$ kohle-cli set-cap Groceries 250 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 250.00, day 1
$ kohle-cli set-cap Groceries 300 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 300.00, day 1
$ kohle-cli undo 4
Error: Cannot undo group 4 (set-cap Groceries 250 from 2026-01-01): group 5 (set-cap Groceries 300 from 2026-01-01) changed the same rows later. Undo 5 first.
$ kohle-cli undo 5
Undid group 5: set-cap Groceries 300 from 2026-01-01
$ kohle-cli undo 4
Undid group 4: set-cap Groceries 250 from 2026-01-01
$ kohle-cli list-caps
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  200.00  day 1
$ kohle-cli undo 4
Error: Group 4 is already undone by group 7; redo, or undo 7
$ kohle-cli undo
Undid group 3: set-cap Groceries 200 from 2026-01-01
$ kohle-cli undo
Error: Group 2 writes accounts, which undo does not cover yet
$ kohle-cli redo
Redid group 3: set-cap Groceries 200 from 2026-01-01
```

`redo` is refused in the same way when a later change touched the rows it would
write. Undoing an undo, by its group number, is the same as redoing it.

## When something has taken its place

`redo` is also refused when something added since holds the place of a row it
would bring back, such as a cap for the same account and date. Undo the group
that added it. To then redo the first change, name its undo group: a bare `redo`
would bring back what you have just undone, which is now the newest undo.

```console
$ kohle-cli add-account Groceries --type expense
Added account Groceries (expense) with id 2
$ kohle-cli set-cap Groceries 200 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 200.00, day 1
$ kohle-cli undo
Undid group 3: set-cap Groceries 200 from 2026-01-01
$ kohle-cli set-cap Groceries 220 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 220.00, day 1
$ kohle-cli redo
Error: Cannot redo group 3 (set-cap Groceries 200 from 2026-01-01): a row from group 5 (set-cap Groceries 220 from 2026-01-01) holds the same unique key. Undo 5 first.
$ kohle-cli undo 5
Undid group 5: set-cap Groceries 220 from 2026-01-01
$ kohle-cli undo 4
Redid group 3: set-cap Groceries 200 from 2026-01-01
$ kohle-cli list-caps
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  200.00  day 1
```

## What cannot be undone

- `init` and `migrate`.
- Groups recorded before kohle kept the values an update replaced.
  `list-operations` marks them, and `init`'s group, `not undoable`.

`undo` and `redo` write to the ledger, so a reader device refuses them (see
[Several devices](several-devices.md)).
