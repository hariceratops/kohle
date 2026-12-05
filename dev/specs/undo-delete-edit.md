# Undo, delete and edit

## Overview

Kohle records every write as an `Operation` in an `OperationGroup`, one group
per use case, through the decorators in `kohle/infrastructure/crud.py`. The
record says that something happened, but not what it replaced: `field` and
`state` are never filled, and a group does not say which command wrote it.
This feature makes the audit trail strong enough to revert a whole group
atomically. Undo then means "this group never ran", it works the same for
every write, and it serves both the CLI and the TUI.

## Decisions (made by the user, 2026-11-27)

- **Undo is a generic, atomic revert of one `OperationGroup`, driven by the
  audit trail.** This overturns the brief this spec replaces. The brief listed
  "generic undo from the audit trail" under Directions rejected and proposed
  per-operation domain compensations instead. The user rejected that: the
  CRUD layer and operation groups were designed so that every group can be
  tracked and reverted atomically, and the TUI's undo depends on it.
- **`Operation.field` and `Operation.state` are filled, not dropped.**
- **A revert is a soft delete, never a physical delete** (conflict B below).
- **The feature lands before the January rollout.** It stays item 4 in the
  agreed brief order. `dev/roadmap.md` still lists `undo-delete-edit` under
  early 2027; updating the roadmap is the user's call.
- **Corrections and undo run only on the writer device.** This was settled
  in the brief and still holds.

### Conflicts with other documents, and how they are resolved

- **A. `audit-trail-replay-and-handshake`** calls storing values in
  `Operation.state` "the worse variant". That judgement concerns replay to
  reader devices, where sending the current rows is enough. Undo needs the
  values a row had before the group ran, which the current rows cannot
  provide. Both stand: replay keeps capturing current rows, and undo stores
  before-values. That brief's line applies to replay only.
- **B. `transfer-rules-and-remittance-pairing`** (frozen) says "nothing is
  edited, voided or deleted", and the brief this spec replaces rejected hard
  deletes. Undo amends the append-only principle. A reverted row is marked
  deleted and stays in its table, so no ledger data is ever destroyed. The
  existing corrections keep posting adjusting entries as before.
- **C. `Classification` rows are the ML training labels.** They cannot be
  reconstructed afterwards. A revert soft-deletes them and never destroys
  them.

## Requirements

- **What a revert does, per action.**
  - A created row is marked deleted.
  - An updated row gets its before-values back.
  - A deleted row (already a soft delete today) has `deleted_at` cleared.
  - After the revert, every report, for any date, reads as if the group had
    never run, so `net-worth-history` changes retroactively.
- **Soft delete everywhere.** These tables gain `deleted_at`, because they
  have none today:
  - `prices` and `price_bindings`;
  - `settings` and `sampling_rule_lists`;
  - `state_entries` and `cap_entries`.

  Every read path filters to live rows; today only rule reads do. A test
  enforces the filtering.
- **What an Operation records.**
  - An update records one Operation per changed column: `field` holds the
    column name, `state` the before-value, and a new column the after-value.
  - One codec covers Decimal, date, datetime, enum and NULL.
  - Creates and deletes carry no values, because the row stays in its table.
- **Undo and redo.**
  - `undo` reverts the newest group that has not been undone and is not
    itself an undo. If that group cannot be undone, `undo` refuses and says
    why; it does not skip past the group to an older one.
  - `undo GROUP` reverts any group, subject to the refusals below.
  - `redo` reverts the newest undo.
  - An undo is itself a recorded group, linked to the group it reverted.
  - There is no separate redo stack, and a new write does not clear redo; the
    refusals decide.
  - All of this also applies to redo.
- **Refusals.** A refused undo writes nothing and names the groups that block
  it. There is no automatic cascade; the user undoes the blockers first,
  newest first. Undo is refused when any of these hold:
  - (a) a later live group touched an entity that this group touched;
  - (b) a live row references a row this group created. Examples: lines
    posted to an account it added, a split on an entry it imported, a mirror
    absorbed by a transfer it posted.
  - (c) the lot replay fails once the revert is applied, as when a later sale
    consumed a lot this group bought. This is checked in the same
    transaction.
- **An undone action can be done again from scratch.** Uniqueness and import
  dedup apply only to live rows, so each of these works again after an undo:
  - re-importing the same statement into the same account;
  - adding an account with the same name;
  - fetching the same close;
  - setting the same state date.
- **Every runtime write is recorded with what undo needs.**
  - Journal lines belong to their entry. They are written and reverted with
    it, and never updated alone.
  - `init` and `migrate` cannot be undone.
  - A test fails any runtime write that is not recorded with its before-values.
- **Groups from before this feature cannot be undone.** `undo` refuses them,
  and `list-operations` marks them as such.
- **Existing corrections stay unchanged.** These are `reclassify`,
  `split-line` / `unsplit-line`, `join-transfer` / `unjoin-transfer`,
  `complete-remittance` / `uncomplete-remittance`, and `edit-rules`.
  - A correction says "it happened, then it was fixed", and sets the
    `corrected` label. Undo says "it never happened".
  - Undoing a correction's group works like undoing any other group.
  - No new per-operation correction commands are added.
- **Group label.**
  - Each group records its operation and key arguments as a short label, for
    example "import-statement Checking (42 entries)" or
    "reclassify 118 → Groceries". It also records the group it undid, if any.
  - The use case sets the label, so the CLI and the TUI show the same text.
  - `list-operations` shows the group, the time, the label and which group
    undid it.
  - Groups from before this feature have no label.
- **The TUI.** This spec delivers frontend-neutral undo and redo use cases,
  which return what they reverted, and the CLI commands. One use-case call is
  one group, and so one undo step. Key bindings and a history screen belong
  to `tui-wiring`.
- **Writer device only.** `undo` and `redo` are writes. A reader device
  refuses them through the existing guard.

## Goals

- **One undo for every write.** The following mistakes are fixed by undoing
  their group, with nothing left behind in any report:
  - a typo'd account or unit, or a wrong price binding;
  - a bad `fetch-prices` run;
  - a wrongly recorded hand entry;
  - a whole import, a `classify-rules` run;
  - a state or cap entered at the wrong date.
  - Testable: record a 50.00 entry from Checking to Groceries and undo it.
    `balance Checking`, `balance Groceries` and `net-worth` then match their
    output from before the entry. `entries-in-period` no longer lists it.
  - Testable: import a statement into the wrong account, undo the group,
    then import the same file into the same account again. The second import
    writes the same entries anew, and the first import's entries appear in no
    report.
  - Testable: `set-cap` changes Groceries' cap from 200 to 250, and undoing
    that group makes `list-caps` show 200 again. `redo` makes it show 250.
- **Undo never leaves a broken ledger.**
  - Testable: buy 10 of a security, then sell 10. Undoing the buy is refused
    and names the sale's group, and nothing is written.
  - Testable: add account X, then record an entry to it. Undoing the
    add-account group is refused and names the record group.
- **All or nothing.** An undo or a redo either reverts every Operation of its
  group or writes nothing. Each one that writes is one audit-trail group.
- **The trail can be read.** `list-operations` shows labels and undo links,
  and it marks the groups that cannot be undone.
- **No regressions.** On a ledger where nothing was undone, every command
  except `list-operations` gives exactly today's output. Existing corrections
  behave as before.
- **Docs.** Each slice that changes behaviour updates its guide page in the
  same PR, with checked `console` examples using fictional data. Undo and
  redo get their own guide section.

## Non-Goals

- Renaming an account.
- Retiring an account or unit long after it was used. Undo covers only one
  whose group nothing depends on.
- Fixing an old mistake that later groups depend on, such as a hand entry
  whose lot was since sold. That still goes through a correcting `record` or
  an existing correction.
- Undoing part of a group, such as one close of a fetch run or one line of an
  import.
- Undoing groups recorded before this feature, `init` or `migrate`.
- Automatic cascading undo of dependent groups.
- TUI key bindings and an undo history screen, which belong to `tui-wiring`.
- Changes to audit-trail replay or to the writer handshake. That brief
  stands, with its `Operation.state` remark read as replay-only.

## Technical Approach

- Python 3.12, `uv`, SQLAlchemy 2.0 and Alembic, with the layering and
  `Result` values described in `AGENTS.md`.
- **Places this touches:**
  - `crud_update`, which captures before- and after-values per column;
  - `DbTransactionContext` and `OperationGroup`, for the label and the undo
    link;
  - the `Operation` model;
  - a migration adding the after-value column, the group columns, and
    `deleted_at` on the six tables named above;
  - every read service, which filters to live rows;
  - import dedup and the unique constraints, which become live-only;
  - the lot replay in `kohle/use_cases/lots.py`, run as refusal check (c);
  - `list-operations`;
  - new `undo` and `redo` commands.
- **Naming.** New commands follow today's naming style.
  `cli-command-naming` comes after this feature and may rename them.
- **Slices.** If later slices slip, slice 1 stands alone: the trail is then
  complete and readable, though nothing can be undone yet.
  1. Before- and after-value capture, the codec, the group label, and
     `list-operations` showing labels and the groups that cannot be undone.
  2. Undo and redo for groups that write no journal entries (settings, state,
     caps, rules, bindings, sampling rules, accounts and units with no lines),
     with refusals (a) and (b). This includes `deleted_at` on the tables
     that lack it, and live-row filtering for them.
  3. Live-row filtering for journal entries and lines, classifications and
     splits. Undo of `record`, of imports and of corrections, with refusal
     (c) and re-doing an undone action from scratch.
- **Testing.**
  - The codec round-trips every column type in use.
  - A test fails any runtime write without a recorded before-value, and any
    read that returns soft-deleted rows.
  - Undo followed by redo restores the ledger exactly, compared row by row on
    live rows.
  - Each refusal has a test that asserts nothing was written.
  - Import, undo and re-import are tested end to end with the fixture
    statements.

### Left to the architect

- The codec: reuse the half-built `kohle/infrastructure/model_serde.py`, or
  replace it.
- The names of the new columns, and how groups from before this feature are
  recognised.
- How live-only uniqueness is enforced, for example with partial unique
  indexes.
- How refusal (b) finds rows that reference a group's creations.
- How the read-filter and write-recording guards are built.
- The label format.

## Open Questions

None from the user. The items under "Left to the architect" are settled in
the design.
