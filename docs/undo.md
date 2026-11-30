# Undo and redo

Each command that changes the ledger is recorded as one group, which
`list-operations` shows (see
[Recording entries](recording-entries.md)). `undo` reverts a whole group, so
that reports read as if the command had never run, and `redo` puts it back.

So far only groups that did nothing but replace values can be undone, such as
setting a cap or a state for a date that already had one, binding a unit to
another price source, or changing only a rule's priority or note. A group that
created or removed a row is refused with a message saying that undo does not
cover it yet.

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
one: it says why it stopped. Below, the last `undo` reaches the group that first
created the cap:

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
Error: Group 3 writes cap_entries, which undo does not cover yet
$ kohle-cli redo
Redid group 4: set-cap Groceries 250 from 2026-01-01
```

`redo` is refused in the same way when a later change touched the rows it would
write. Undoing an undo, by its group number, is the same as redoing it.

## What cannot be undone

- `init` and `migrate`.
- Groups recorded before kohle kept the values an update replaced.
  `list-operations` marks them, and `init`'s group, `not undoable`.

`undo` and `redo` write to the ledger, so a reader device refuses them (see
[Several devices](several-devices.md)).
