# Edit and update

## Overview

Kohle can add, correct and undo rows, but it can't edit them. Every writer
today does one of four things. It creates a row (`AddAccount`, `AddUnit`,
`AddSplitGroup`), appends to an effective-dated history (`SetCap`, `EndCap`,
`MoveState`), posts a correction beside the original (`Reclassify`,
`split-line`, `join-transfer`, `complete-remittance`), or replaces a whole set
(`edit-rules`, `set-sampling-rules`). So the only way to fix a typo in an
account name is to undo its `add-account` group, and that stops working once
anything has been posted to the account. This feature adds one use case per
editable field. Each use case checks what the change would break, records the
change in the audit trail as one group, and can be undone like any other
write. It is also the prerequisite for `tui-wiring`, whose table layer makes a
column editable by binding it to a field-update use case.

## Decisions (made by the user, 2026-12-05)

- **Editable:**
  - account name;
  - account IBAN (set or clear);
  - account parent;
  - unit display name;
  - split group name;
  - the description of any entry that was not imported.
- **Immutable:**
  - account type;
  - unit identifier;
  - unit kind;
  - an entry's date, lines and reference;
  - an imported entry's description.

  These are fixed by undo or by the existing corrections, as before.
- **Rules are not edited here.** Priority, order and note stay file-edited
  through `edit-rules` / `apply-rules`.
- **One use case per field, keyed by id.** The CLI resolves a name to an id
  first, then calls the use case. Each use case has the shape the `tui-wiring`
  direction binds a column to: `execute(id, value)`.
- **Every edit gets a CLI command** in today's verb-object style.
  `cli-command-naming` comes after `tui-wiring` and may rename them.
- **Every undo and redo keeps the tree and IBAN rules.** This holds for every
  kind of group, not only the edits added here. Moves make a broken revert
  common. Without the check, these break the ledger:
  - redoing a `record` after its account gained a child puts postings on a
    parent;
  - undoing an `apply-rules` after a rule's account gained a child restores a
    live rule that points at a parent;
  - redoing an `add-account` restores an IBAN that another account now holds
    in a different spelling.
- **Reserved account names.** `rename-account` never takes an account to or
  from `People`, `Unclassified Expense`, `Unclassified Income` or
  `Pending Remittances`. This replaces an earlier decision in this interview
  that renaming to one of them was allowed as equivalent to creating it. That
  holds only for an empty account. Renaming an existing subtree to `People`
  would move it into the People partition for every past date, and renaming
  an account with postings to `Unclassified Expense` would make kohle adopt it
  as a bucket.
- **Conflict with `dev/specs/undo-delete-edit.md`.**
  - Its Non-Goals list "Renaming an account". This feature takes up that
    non-goal.
  - Its refusals (a) to (c) gain a fourth, below.
  - The frozen spec is not edited.

## Requirements

- **Every edit:**
  - **One call is one group:** one use-case call is one `OperationGroup`,
    recorded through `crud_update`, so it is one undo step.
  - **Labels:** the use case sets a label that names the row and the change,
    for example `rename-account Groceris → Groceries`.
  - **Atomic:** an edit writes all of its change or nothing.
  - **No-op edits:** setting a field to its current value succeeds and writes
    nothing. It leaves no group and so no undo step, and the CLI says that
    nothing changed.
  - **Undo and redo:** an edit is undone and redone like any other group, and
    the existing refusals apply. Undoing a rename is refused when a live row
    has since taken the old name.
- **Account name.**
  - New names are trimmed, refused when empty, and unique among live accounts.
  - `People`, `Unclassified Expense`, `Unclassified Income` and
    `Pending Remittances` are reserved names for `rename-account`. They match
    exactly and case-sensitively.
    - Renaming an ordinary account to a reserved name is refused, even when no
      account has that name yet.
    - Renaming an account that has a reserved name is refused, whether the new
      name is ordinary or another reserved name.
    - Renaming a reserved account to its own current name is a quiet no-op,
      like any other no-op edit.
  - `add-account` is unchanged in this respect. It still accepts a reserved
    name, which is how `People` comes to exist.
- **Account IBAN.**
  - Set, or cleared with an explicit option; an empty string does not clear
    it.
  - Refused when its normalised form (`normalise_iban`) equals the IBAN of
    another live account.
  - The same normalised check is added to `add-account`.
  - The IBAN is still stored as typed.
- **Account parent** (`move-account`).
  - Moving to the top level is allowed, and the child's type need not match
    the parent's.
  - A move is refused when:
    - the new parent has postings;
    - the move would create a cycle;
    - the account moves into or out of the `People` subtree;
    - a live rule sends lines to the new parent;
    - the new parent is `Unclassified Expense`, `Unclassified Income` or
      `Pending Remittances`, whether or not it has postings;
    - the account being moved is one of kohle's four own accounts.
  - `add-account --parent` gains two of these refusals: a live rule sending
    lines to the parent, and a bucket as the parent.
- **Unit display name.** Trimmed. An empty name falls back to the identifier,
  as `add-unit` does.
- **Split group name.** Trimmed, refused when empty, and unique among live
  groups.
- **Entry description** (keyed by entry id).
  - Editable on any entry that was not imported: entries from `record` and
    `record-split`, and kohle's adjusting, mirror, split, completion and
    reversal entries.
  - May be set to empty.
  - Refused on imported entries, both cash rows and broker trades.
- **Every undo and redo keeps the tree and IBAN rules.** This covers any
  group: edits, `record`, imports, `apply-rules`, `add-account` and the rest.
  An undo or redo is refused when the rows it restores, re-creates or
  re-points would leave any of these in place:
  - postings on an account that has children (leaf-account rule);
  - a live rule whose account has children (rule-target rule);
  - a child under `Unclassified Expense`, `Unclassified Income` or
    `Pending Remittances` (buckets have no children);
  - a cycle in the account tree;
  - two live accounts whose IBANs are equal once normalised.

  The refusal names the reason and writes nothing, like the existing
  refusals.
- **Only what the revert affects is checked.** A ledger that already breaks
  one of these rules, from before this feature, does not block an unrelated
  undo.

## Goals

- **Fix a name without losing history.**
  - Testable: add Groceris, record an entry to it and `set-cap` it. Then run
    `rename-account Groceris Groceries`. `balance Groceries`, `list-caps` and
    `entries-in-period` show the same figures under the new name.
  - `undo` brings back the old name everywhere, and `redo` brings back the new
    one.
- **Edits refuse what would break the ledger or kohle's own lookups.**
  - Testable: renaming `Unclassified Expense` is refused, and so is moving
    `People`.
  - Testable: on a ledger with no `People` account, renaming Friends to
    `People` is refused and nothing is written. `add-account People --type asset`
    still works.
  - Testable: moving an account under a parent that has postings is refused,
    and nothing is written.
  - Testable: setting an IBAN that differs from another account's IBAN only in
    spaces or case is refused.
  - Testable: changing the description of an imported entry is refused.
- **Undo and redo never leave a broken tree or a duplicated IBAN, for any
  group.** Each of these is refused, names the reason, and writes nothing:
  - Testable: move Groceries from Food to Home, then record an entry to Food,
    then undo the move.
  - Testable: record an entry to Groceries, undo it, add a child under
    Groceries, then redo the entry.
  - Testable: apply a rule file with a rule to Groceries, retire the rule
    with a second apply, add a child under Groceries, then undo the second
    apply.
  - Testable: add Savings with IBAN `DE89 3704 0044 0532 0130 00`, undo it,
    add Spare with `DE89370400440532013000`, then redo the add of Savings.
  - Testable: an undo of an unrelated group (a `set-cap`) still works on a
    ledger that already holds a rule pointing at a parent.
- **No-op edits leave no trace.**
  - Testable: renaming an account to its current name leaves
    `list-operations` unchanged.
- **No regressions.**
  - Every existing command gives exactly today's output.
  - Two exceptions. `add-account` now refuses two things it accepted before:
    a normalised-IBAN clash, and a parent that is a rule target or a bucket.
    `undo` and `redo` now refuse a revert that would break the tree or IBAN
    rules.
- **Docs.**
  - Each slice updates its guide page with checked `console` examples using
    fictional data.
  - The accounts page states what a rename does not reach. A rule file
    rendered before the rename is refused as stale by `apply-rules`; a fresh
    `show-rules` shows the new name. The user's own scripts that pass the old
    name stop finding the account. Audit-trail labels keep the old name as
    history.

## Non-Goals

- **Editing rules outside the rule file** (priority, order or note). No
  rule-edit use cases are built here. An idea for `tui-wiring`, not designed
  here: for complex objects such as rules, the TUI embeds a text editor in a
  frame, editing the rule file through the existing `edit-rules` /
  `apply-rules` flow rather than editing rules as rows.
- **Changing an account's type, or a unit's identifier or kind.**
- **Editing an entry's date, lines or reference, or an imported entry's
  description.**
- **A user note column on entries.**
- **New edits for caps, states, price bindings, settings or sampling rules.**
  `set-cap`, `end-cap`, `move-state`, `set-price-source`, `set-setting` and
  `set-sampling-rules` already update or replace these.
- **A generic "set any column" use case**, or one use case that changes
  several fields as one undo step.
- **Warnings after a rename** about rule files on disk or the user's scripts.
- **Finding kohle's own accounts by a stored marker** instead of by name.
  Qualified account paths stay a separate brief (`qualified-account-paths`).
- **IBAN format or checksum validation**, and normalising IBANs already
  stored.
- **Rewriting audit-trail labels** after a rename.
- **Any TUI work**, which belongs to `tui-wiring`: screens, columns, pickers,
  key bindings.

## Technical Approach

- **Stack:** Python 3.12, `uv`, SQLAlchemy 2.0 and Alembic, with the layering
  and `Result` values described in `AGENTS.md`. No migration is expected.
- **Recording is already in place.**
  - `crud_update` records one `Operation` per changed column, with before- and
    after-values.
  - The group is created on the first recorded write, so a no-op leaves none
    by construction.
  - `unique_conflicts_service` already refuses an undo that would clash on a
    live unique key.
  - Precedents for updating in place: `update_rule_service`,
    `_update_cap_entry_service`, `_update_price_binding_service`,
    `_update_setting_service`, `_update_state_entry_service`, and the
    classification and split setters.
- **What undo checks today** (`kohle/use_cases/operations.py`): later
  touches, live referrers, unique conflicts and the lot replay. It checks
  none of the leaf-account, rule-target, bucket, cycle or normalised-IBAN
  rules, for any kind of group. The undo and redo check above is new, and it
  amends the frozen undo spec's refusals.
- **Facts the checks rest on:**
  - **Names are global.** Account names are globally unique and looked up by
    bare name (`uq_account_name`). Stored data refers to accounts by id, so
    reports, caps, rules and splits follow a rename without a migration.
  - **The four names kohle looks up.**
    - All four are looked up by name, through `PEOPLE_ROOT`,
      `UNCLASSIFIED_EXPENSE`, `UNCLASSIFIED_INCOME` and `PENDING_REMITTANCES`
      in `kohle/use_cases/accounts.py`.
    - The three buckets are made by `get_or_create_account`, so after a
      rename the next import would create a fresh bucket.
    - Budgeting also finds the `Unclassified Expense` subtree by name.
  - **Leaf accounts.** Only leaf accounts may be posted to (`validate_lines`).
    An import that matches a rule whose account has gained a child fails
    loudly rather than falling back to a bucket (`journal.py`, around line
    498). `ApplyRuleFile` checks that the rule's target is a leaf only when a
    file is applied.
  - **IBANs.** They are stored as typed, and `uq_account_iban` compares the
    raw text. Matching normalises them. Account IBANs (`account_ibans`) feed
    mirror pairing in future imports, `classify-rules` on lines still in the
    buckets, and `reclassify` to an own account. Classifications and pairings
    already made don't change.
  - **The `People` subtree** sets the net-worth partition for every past date
    (`balance_sheet_accounts`, `own_account`) and decides which transfer
    rules are valid.
  - **Unit names** are display-only (`list-units`). Imports, rule files, price
    lookups and `BASE_CURRENCY` find units by `identifier`.
  - **Telling imported entries apart.**
    - No column records where an entry came from.
    - Imported entries carry the reference `{account id}:{bank reference}`.
      Cash rows have a classification; broker trades have none.
    - `record`, `record-split` and kohle's own entries get uuid references.
    - No code parses descriptions. Rules match a description only on imported
      lines still in a bucket.
  - **Rule file staleness.** The rule file's `base` fingerprint covers the
    rendered body: account names, unit identifiers, order and notes. So a
    rename makes a rendered file stale only when a rule names the account.
    `RulesChanged` already explains the refusal.
- **Places this touches:**
  - `kohle/use_cases/accounts.py`, `units.py` and `splitting.py`, and their
    services;
  - a journal service for the description update;
  - `AddAccount`;
  - the undo and redo path in `kohle/use_cases/operations.py`;
  - `kohle/app/cli/cli.py`;
  - the guide pages `docs/accounts-and-units.md`,
    `docs/people-and-splitting.md`, `docs/recording-entries.md` and
    `docs/undo.md`.
- **Suggested slices.** Each slice stands alone, except that slice 4 needs
  slice 3: a move without the undo check would make broken reverts common.
  1. Renames: account name (with the protected names), unit display name and
     split group name.
  2. Account IBAN, with the normalised check in `set-account-iban` and
     `add-account`.
  3. The undo and redo check for every kind of group: leaf accounts, rule
     targets, buckets, cycles and normalised IBANs.
  4. `move-account`, and the new refusals on `add-account --parent`.
  5. Entry description.

### Left to the architect

- How an imported entry is recognised.
- How undo and redo check only what the revert affects. That means the rows
  it restores, re-creates or re-points, and the accounts, rules and IBANs
  those touch. A ledger that already breaks a rule elsewhere must not block an
  unrelated undo.
- Command names and argument spelling. These are verb-object, for example
  `rename-account`, `set-account-iban`, `move-account`, `rename-unit`,
  `rename-group` and `set-entry-description`. Also how clearing an IBAN and
  moving to the top level are spelled.
- Where the name-to-id lookup lives for the CLI.
- Error types and message wording.

## Open Questions

None from the user. The items under "Left to the architect" are settled in
the design.
