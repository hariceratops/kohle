# Design: Edit and update

Spec: `dev/specs/edit-and-update.md` (frozen).
Issues: `dev/issues/146`–`152`.

Precedents, cited by short name:

- **UD**: `dev/design/undo-delete-edit.md` (the undo engine this extends)
- **TR**: `dev/design/transfer-rules-and-remittance-pairing.md`
- **IP**: `dev/design/importer-plugins-for-assets.md` (the scoped import reference)

Layering per `AGENTS.md` stays `app -> use_cases -> services ->
infrastructure/domain`. Only services touch a `Session`. Functions return
`Result[T, E]`; domain errors are `Exception` subclasses used as values.

**Upstream state this design assumes.**

- The spec is in `dev/specs/`, so it is treated as frozen. It and issues
  146–152 are untracked in git on branch `edit-and-update`.
- Issue 149's last criterion (the "give an account with entries a child"
  recipe) was added after the spec froze. §16 checks it against this design.
- Where the spec or the issues are wrong, underspecified or contradict each
  other, §17 lists it. Nothing there is decided silently; each item says what
  this design assumes until the user answers.
- The slice order and the issue changes it needs are in §15. The issues are
  not edited here.

---

## 1. Summary of the shape

| Concern | Decision | § |
|---|---|---|
| Use-case shape | One `UnitOfWork` per field, `execute(id, value) -> Result[Edited[V], E]`. `Edited(before, after)` and `changed`. | 2 |
| Order inside every edit | Load by id → normalise the value → **no-op check** → refusals → label → one `crud_update` service call. A no-op returns before any refusal and writes nothing. | 2.2 |
| Name-to-id lookup | Read-only use cases `FindAccountId`, `FindUnitId`, `FindSplitGroupId`, beside the entity's other use cases. The CLI calls one, then the edit, as two transactions. | 10.2 |
| Reserved names | `KOHLE_ACCOUNT_NAMES` (`People` plus the three buckets) in `accounts.py`, matched exactly. Rename to or from one is refused; moving one is refused. | 3 |
| Tree and IBAN rules | One definition, shared by `add-account`, `move-account`, `set-account-iban` and undo: `parent_break`, `cycle_break`, `iban_break`, each returning a `TreeBreak` (the refusal plus the live rows in the way). | 8 |
| Undo and redo | A new refusal **(e)** in `_revert`, after (b) and before (c): `revert_tree_break(ctx, restored, repointed)` checks only the rows the revert made live or whose `parent_id` / `iban` it set, and the accounts, rules and IBANs those touch. | 9 |
| Imported entries | Recognised by reference shape: `{account id}:{bank reference}`. One `import_reference` builds it (used by `ImportStatement`), one `is_imported` reads it. | 7 |
| CLI | `rename-account OLD NEW`, `rename-unit IDENTIFIER NAME`, `rename-group OLD NEW`, `set-account-iban ACCOUNT (IBAN \| --clear)`, `move-account ACCOUNT (PARENT \| --top-level)`, `set-entry-description ENTRY DESCRIPTION`. | 10 |
| Errors | New `AccountError`, `UnitError`, `SplitError` and `JournalError` subclasses; `DuplicateIBAN` gains the clashing spelling and holder; `BlockReason.tree`. | 11 |
| Migrations | None. | – |
| Slice order | 146 → 147 → **150** → 148 → 149 → 151 → 152. | 15 |

**New files**

| File | Contents | Slice |
|---|---|---|
| `kohle/use_cases/edits.py` | `Edited[V]` | 146 |

**Changed:** `kohle/use_cases/accounts.py`, `units.py`, `splitting.py`,
`journal.py`, `operations.py`; `kohle/services/account_services.py`,
`unit_services.py`, `split_services.py`, `journal_services.py`;
`kohle/domain/domain_errors.py`; `kohle/app/cli/cli.py`; `tests/test_reader.py`
(`_WRITE_ARGV`), `tests/test_undo_guarantees.py` (§13.2); the guide pages
`docs/accounts-and-units.md`, `docs/people-and-splitting.md`,
`docs/recording-entries.md`, `docs/undo.md`; `AGENTS.md` (152).

**The existing patterns this follows.**

- **Recording is already done.** `crud_update` writes one `Operation` per
  changed column with before- and after-values (UD §3), and the group is
  created on the first recorded write. The edit use cases add no recording
  code. Each one sets `ctx.label` and calls one update service.
- **Update services keyed by id**, shaped like `update_rule_service`,
  `set_mirror_service` and `_update_cap_entry_service`: they load the row in
  `ctx.run`, assign, and map a unique violation to the domain's duplicate
  error with `check_if_unique_constraint_failed`.
- **Names live where their concept lives.** `PEOPLE_ROOT` and the bucket
  names are in `accounts.py`, and so are the new constants and the tree rules.
  `normalise_iban` stays in `conditions.py` and is imported. This adds no
  import cycle: neither module imports another use-case module.
- **Undo refusals are post-write checks in the revert's own transaction**
  (UD §7, TR §9.4). A domain module owns the rule and `operations.py` calls
  it through a `Result`, as it calls `lots.replay_ledger` for (c).
  `operations.py` still names no model.
- **Refusals name their blockers** through `_writer_blockers` and
  `writers_of_service` (UD §7.5, §18.2).
- **Commands are registered in `test_reader.py`'s `_WRITE_ARGV`**, which
  both guards iterate.

---

## 2. The edit use cases

### 2.1 `Edited`

```python
# kohle/use_cases/edits.py
@dataclass(frozen=True, slots=True)
class Edited[V]:
    """What an edit left in its field. `before == after` means the call changed
    nothing: it wrote nothing and left no group."""

    before: V
    after: V

    @property
    def changed(self) -> bool:
        return self.before != self.after
```

- **`after` is the stored value after normalisation.** It is the trimmed name,
  the identifier `rename-unit` fell back to, or `None` for a cleared IBAN or a
  top-level parent. The CLI prints from it instead of repeating the
  normalisation.
- **`before` is there so a no-op needs no separate flag.** It also mirrors the
  trail's `Change(before, after)`, so a frontend can show what an edit
  replaced.
- **No ORM row crosses the session** (UD §8): the values are `str`, `int` or
  `None`.

### 2.2 The order of steps, the same in every edit

1. **Load the row by id**, live only (§2.4). If it is missing, return the
   entity's `…IdNotFound`.
2. **Normalise the value**: trim, or fall back to the identifier.
3. **No-op.** If the normalised value equals the stored one, return
   `Ok(Edited(current, current))`. Nothing is labelled or written.
4. **Refusals**, in the order listed per field below.
5. **Label** on `ctx.label`, then **one update service call**, which
   `crud_update` records as one `Operation`.
6. Return `Ok(Edited(before, after))`.

**Why the no-op check comes before every refusal.**

- The spec states it for one case: "renaming a reserved account to its own
  current name is a quiet no-op". Its general rule, "setting a field to its
  current value succeeds and writes nothing", is under "Every edit".
- `tui-wiring` binds a table column to these use cases. A cell committed
  without a change must never raise an error dialog. That includes the
  description cell of an imported entry and the parent cell of `People`.
- Placing it first is the only rule that holds for all six use cases without
  a per-field exception. It is recorded in §17 (G2) and confirmed by the user.

**Why the use case returns before calling the service**, rather than relying
on `crud_update` recording nothing for an unchanged column (UD §3.3):

- the refusals must be skipped, which needs the comparison anyway;
- the CLI must say that nothing changed;
- the "no group" guarantee then does not depend on the capture listener's
  treatment of an equal value.

### 2.3 The six use cases

| Use case (module) | `execute` | Normalise | No-op when | Refusals, in order | Service | Label |
|---|---|---|---|---|---|---|
| `RenameAccount` (`accounts.py`) | `(account_id: int, name: str) -> Edited[str]` | `strip()` | equals `account.name` | `EmptyAccountName`; `KohleAccountFixed(old, "renamed")` when the current name is reserved; `ReservedAccountName(new)` when the new name is; `DuplicateAccountName(new)` from `uq_account_name` | `rename_account_service` | `rename-account Groceris → Groceries` |
| `SetAccountIban` (`accounts.py`) | `(account_id: int, iban: str \| None) -> Edited[str \| None]` | none: stored as typed | equals `account.iban` exactly (`None == None` included) | `EmptyIBAN` when `iban` is not `None` and `normalise_iban(iban) == ""`; `iban_break` (§8.3) | `set_account_iban_service` | `set-account-iban Checking: - → DE89 3704 0044 0532 0130 00` |
| `MoveAccount` (`accounts.py`) | `(account_id: int, parent_id: int \| None) -> Edited[int \| None]` | none | equals `account.parent_id` | `AccountIdNotFound(parent_id)`; `KohleAccountFixed(name, "moved")`; `MoveAcrossPeople`; `cycle_break`, then `parent_break` (§8) | `set_account_parent_service` | `move-account Groceries: Food → Home`, top level `→ -` |
| `RenameUnit` (`units.py`) | `(unit_id: int, name: str) -> Edited[str]` | `strip() or unit.identifier`, as `AddUnit` | equals `unit.name` | none | `rename_unit_service` | `rename-unit ACME: Acme Global Equity → Acme World Equity` |
| `RenameSplitGroup` (`splitting.py`) | `(group_id: int, name: str) -> Edited[str]` | `strip()` | equals `group.name` | `EmptySplitGroupName`; `DuplicateSplitGroup` from `uq_split_group_name` | `rename_split_group_service` | `rename-group Trip → Lisbon 2026` |
| `SetEntryDescription` (`journal.py`) | `(entry_id: int, description: str) -> Edited[str]` | none: stored as typed, as `record` stores it; `""` allowed | equals `entry.description` | `ImportedEntryDescription(entry_id)` when `is_imported(entry.reference)` | `set_entry_description_service` | `set-entry-description 12: Corner shop → Corner shop and bakery` |

- **Labels** follow UD §4.1: `<command> <row>: <before> → <after>`, with `-`
  for `None`, as `list-operations` prints NULL. `rename-account` and
  `rename-group` drop the colon, because the row is named by its old value, as
  in the spec's example. Descriptions go through `journal._one_line`. An empty
  description shows as `""`. The implementer settles the exact wording with
  the docs pages, as UD §4.1 allowed.
- **Each label names its command** (UD §16.8). `cli-command-naming` updates
  these strings when it renames the commands.

### 2.4 Services

| Service | Module | Shape |
|---|---|---|
| `account_by_id_service(ctx, account_id) -> Account` | `account_services.py` | filtered select, `AccountIdNotFound` when absent |
| `rename_account_service(ctx, account_id, name)` | same | `@crud_update`; `uq_account_name` → `DuplicateAccountName(name)` |
| `set_account_iban_service(ctx, account_id, iban)` | same | `@crud_update` |
| `set_account_parent_service(ctx, account_id, parent_id)` | same | `@crud_update` |
| `posted_entry_ids_service(ctx, account_id) -> list[int]` | same | distinct entry ids of live lines on the account; replaces `account_has_postings_service`, whose only caller is `AddAccount` |
| `rename_unit_service(ctx, unit_id, name)` | `unit_services.py` | `@crud_update`; the by-id read reuses `units_by_id_service` |
| `split_group_by_id_service`, `rename_split_group_service` | `split_services.py` | as the account pair; `uq_split_group_name` → `DuplicateSplitGroup(name)` |
| `set_entry_description_service(ctx, entry_id, description)` | `journal_services.py` | `@crud_update`; the by-id read reuses `entry_by_id_service` |
| `entry_account_ids_service(ctx, entry_ids) -> set[int]` | `journal_services.py` | the accounts the live lines of those entries post to; used by §9 |

- **By-id reads are a filtered `select`, not `session.get`.** A `get` can
  return a soft-deleted row from the identity map without issuing a query, so
  the live-row criteria (UD §5.2) would never see it. `entry_by_id_service`
  and `get_account_by_name_service` already read this way.
- **The update services keep the precedent's not-found branch** (`session.get`,
  then a typed error when `None`), like `update_rule_service`. Inside one
  transaction after the use case's read, `session.get` hits the identity map.
- **No unique violation is mapped in `set_account_iban_service`.** The
  normalised pre-check (§8.3) already covers every exact duplicate. A
  concurrent writer surfaces as `LedgerBusy`, not as a constraint failure
  (UD §14, Concurrency).

---

## 3. Account name and the reserved names (issue 146)

```python
# kohle/use_cases/accounts.py, beside PEOPLE_ROOT and the bucket names
BUCKET_NAMES = (UNCLASSIFIED_EXPENSE, UNCLASSIFIED_INCOME, PENDING_REMITTANCES)
# The four accounts kohle looks up by name. Not "own accounts": own_account()
# already means the user's balance-sheet accounts outside People.
KOHLE_ACCOUNT_NAMES = (PEOPLE_ROOT, *BUCKET_NAMES)
```

- **Exact, case-sensitive matching** (spec). `people` is an ordinary name.
- **Both directions are refused**, even when no account has the reserved name
  yet (spec testable: renaming Friends to `People` on a ledger without one).
- **`AddAccount` is unchanged in this respect.** It still accepts a reserved
  name, which is how `People` comes to exist.
- **Uniqueness is the database's job**, as in `add_account_service`. There is
  no pre-check query. `DuplicateAccountName` keeps its message.
- **What a rename reaches.** Stored data refers to the account by id, so
  reports, caps, rules, splits and classifications follow it. The guide states
  what it does not reach (§12):
  - a rule file rendered earlier is refused as stale, **when one of its rules
    names the account** (the fingerprint covers names; §17 G4);
  - the user's own scripts that pass the old name;
  - audit-trail labels, which keep the old name.
- **Undoing a rename** is the generic revert of an update. Refusal (d), the
  live unique key check (UD §7.4), already refuses it when a live account has
  since taken the old name, and names the group that created that account.
  Nothing is added for this.

---

## 4. Account IBAN (issue 148)

- **Set, or cleared with an explicit `None`.** The use case refuses `""`, and
  anything that normalises to `""`, with `EmptyIBAN`, so an empty string never
  clears. The CLI spells clearing `--clear` (§10).
- **Stored as typed**, as today. Nothing normalises stored IBANs (spec
  Non-Goal).
- **The clash check is `iban_break` (§8.3)**: refused when
  `normalise_iban(iban)` equals the normalised IBAN of another live account.
  Respelling an account's own IBAN, for example adding spaces, is allowed,
  because the account itself is excluded.
- **`add-account` gains the same check** through the same function, before the
  insert (§5.3).
- **The guide's IBAN paragraph is wrong today and is corrected in 148.** It
  says the IBAN "is not something an import is matched against". Account
  IBANs feed mirror pairing through `account_ibans` (spec, Facts).

---

## 5. Account parent (issue 149) and `add-account --parent`

### 5.1 `MoveAccount`

The refusals run in this order, after the no-op check. The first three are
about the account being moved, the last two about where it goes:

1. `parent_id` names no live account: `AccountIdNotFound(parent_id)`. This is
   reachable from a frontend holding a stale id. The CLI resolves names first.
2. The account's name is in `KOHLE_ACCOUNT_NAMES`: `KohleAccountFixed(name,
   "moved")`.
3. **People partition.** `people_account_ids(ctx)` is the People subtree,
   root included. It is empty when there is no `People` account. The move is
   refused with `MoveAcrossPeople(name, into=...)` when
   `(account.id in people) != (parent_id in people)`. A top-level parent is
   outside People. A move within the People subtree is allowed.
4. `cycle_break(account, parent, parents)` (§8.2).
5. `parent_break(ctx, parent)` (§8.1): postings, then a live rule, then a
   bucket.

- **A move to the top level** (`parent_id=None`) runs only steps 2 and 3.
- **The types need not match** (spec). Nothing compares them.
- **The account being moved may have postings, rules, caps and children.** It
  stays what it was, and its subtree goes with it. Only the new parent is
  checked for postings and rules.
- **Reads.** `list_accounts_service` once, giving the account, the parent, and
  the `parents` map for the cycle walk.

### 5.2 Why moves are refused when they are

| Refusal | What it protects |
|---|---|
| New parent has postings | Leaf-account rule: its postings would sit on a parent (`ParentHasPostings`, as `add-account`). |
| Live rule sends lines to the new parent | Rule-target rule. An import matching it would then fail loudly (`journal.py`, around line 498), and `ApplyRuleFile` checks targets only when a file is applied. This covers every rule kind: a remittance rule's account is where its completion posts. |
| New parent is a bucket | `get_or_create_account` and budgeting find the buckets by name, and the budget's Unclassified row is the bucket's subtree. |
| Cycle | `descendant_account_ids_service` terminates on a cycle but returns a wrong subtree. |
| Into or out of People | People membership sets the net-worth partition for every past date, and which transfer rules are valid. |
| One of kohle's four | They are found by name and by place. `People` is a root, and the buckets are where imports land. |

### 5.3 `add-account --parent`, and `add-account --iban`

```
name empty                → EmptyAccountName            (unchanged)
parent not found          → ParentAccountNotFound       (unchanged)
parent_break(parent)      → ParentHasPostings           (unchanged message, still first)
                          → ParentIsRuleTarget          (new, 149)
                          → ParentIsBucket              (new, 149)
iban_break(iban, None)    → DuplicateIBAN               (new for a differently spelled clash, 148)
insert                    → DuplicateAccountName        (unchanged, from the constraint)
```

- **All checks run before the insert,** so a refused `add-account` creates no
  group even transiently.
- **Today's output is unchanged for every input refused today by a single
  rule.** `ParentHasPostings` stays the first parent check. An exact IBAN
  duplicate now meets `iban_break` before the constraint, but
  `DuplicateIBAN` keeps the exact text `IBAN <iban> already exists` when the
  spellings match (§11).
- **Inputs that break two rules may report a different one than today.** For
  example, a duplicate name under a parent that is a rule target. Every such
  case involves one of the new refusals the spec lists as `add-account`'s
  exception. §17 G3 records it. The alternative is in §14, Alternatives
  rejected.
- **`account_has_postings_service` is deleted** once `parent_break` replaces
  its one call. `posted_entry_ids_service` answers the same question and also
  names the entries, which undo needs (§9.4).

---

## 6. Unit name and split group name (issue 147)

- **`RenameUnit`**: trimmed, and an empty name falls back to the identifier,
  as `AddUnit` does. There are no refusals. The identifier and the kind are
  not parameters, so they cannot change, the way `update_rule_service` makes
  a rule's immutability structural.
- **Unit names are display-only and not unique**, so undoing a `rename-unit`
  has no "old name taken" refusal. The spec's "Undoing a rename is refused
  when a live row has since taken the old name" applies to account and group
  names only (§17 G6).
- **`RenameSplitGroup`**: trimmed, refused when empty (`EmptySplitGroupName`)
  or taken by a live group (`DuplicateSplitGroup`, from the constraint). After
  the rename, `split-line --group` and `settle-up --group` find it by the new
  name, because they look it up by name each time. (d) refuses the undo when
  the old name has been taken.

---

## 7. Entry description, and recognising an imported entry (issue 151)

### 7.1 The predicate

```python
# kohle/use_cases/journal.py
def import_reference(account_id: int, bank_reference: str) -> str:
    """The reference of an imported row: the plugin's own, scoped by the cash
    account (IP §4.4). The one place the form is written; is_imported reads it."""
    return f"{account_id}:{bank_reference.strip()}"


def is_imported(reference: str) -> bool:
    account, colon, _ = reference.partition(":")
    return bool(colon) and account.isdigit()
```

- **`ImportStatement` builds its keys with `import_reference`** instead of the
  inline f-string (`journal.py` line 411). The output is identical.
- **Every other entry has a `uuid4().hex` reference**: `record`,
  `record-split`, `post_reversal`, `post_correction`, the split and unsplit
  entries and the remittance completion. A uuid hex string never contains
  `:`.
- **Cash rows and broker trades are both refused.** Whether a classification
  exists only distinguishes the two, and the spec refuses both.
- **Legacy hash references** (64 hex characters, no `:`, from before issue
  026) would read as not imported. IP §8 verified that no ledger holds any,
  and this design rests on that check, as IP's did.
- **`RecordJournalEntry` accepts a caller's reference.** No command reaches
  it, only tests. A test reference of the `digits:` form would read as
  imported. Nothing is guarded for that.

### 7.2 The use case

- **Kohle's own entries are editable**: adjusting, mirror-adjusting, split,
  unsplit, completion and reversal entries. Their stored texts (`Split: …`,
  `Complete: …`) are plain descriptions.
- **Editing a description does not reach the derived text** of entries made
  from it earlier, such as `Split: Dinner`. A later `unsplit-line` reads the
  current description. The guide says so in one sentence.
- **No other check is needed.** No code parses descriptions, and rules match
  a description only on imported lines still in a bucket, which can never be
  edited (spec, Facts).

---

## 8. The tree and IBAN rules: one definition for writes and reverts (150, 148, 149)

```python
# kohle/use_cases/accounts.py
@dataclass(frozen=True, slots=True)
class TreeBreak:
    """A tree or IBAN rule a change would break. `error` is what a command
    refuses with. `rows` are the live rows on the other side of the rule, and
    `column` is the column that put each one there (None: its creation). Undo
    names the groups that wrote them."""

    error: AccountError
    rows: tuple[RowRef, ...] = ()
    column: str | None = None


def parent_break(ctx: DbTransactionContext, parent: Account) -> Result[TreeBreak | None, AccountError]
def cycle_break(child: Account, parent: Account, parents: Mapping[int, int | None]) -> TreeBreak | None
def iban_break(iban: str, account_id: int | None, accounts: Iterable[Account]) -> TreeBreak | None
def ancestors(parents: Mapping[int, int | None], start: int) -> list[int]
def revert_tree_break(
    ctx: DbTransactionContext, restored: Collection[RowRef], updated: Mapping[RowRef, Collection[str]]
) -> Result[TreeBreak | None, AccountError]          # §9
```

**Why one definition.** The spec asks for the same rules in four places:
`add-account`, `move-account`, `set-account-iban`, and every undo and redo.
Four copies of "parent is a bucket" or "normalised IBAN equals another" would
drift. The functions read the ledger as it stands and do not care whether the
change is already flushed. That is why the forward commands can call them
before writing and undo can call them after.

### 8.1 `parent_break`: what a parent must not be

In this order:

1. **Has postings**: `posted_entry_ids_service(parent.id)` is non-empty →
   `TreeBreak(ParentHasPostings(parent.name), rows=entries, column=None)`.
2. **Is a rule target**: `list_rules_service` (live rules, already loaded
   with their accounts) has one with `account_id == parent.id` →
   `TreeBreak(ParentIsRuleTarget(parent.name), rows=rules, column=None)`.
3. **Is a bucket**: `parent.name in BUCKET_NAMES` →
   `TreeBreak(ParentIsBucket(parent.name))`, with no rows: no group put it
   there.

Postings come first so that `add-account`'s message for a parent with
postings is unchanged when the parent is also a bucket (§5.3).

### 8.2 `cycle_break` and `ancestors`

- **`ancestors(parents, start)`** returns `start`, its parent, that one's
  parent and so on. It stops at a root, or at the first id it has already
  seen, so a cycle elsewhere in a damaged ledger cannot hang it. It is pure.
- **`cycle_break(child, parent, parents)`**: when `child.id` is in
  `ancestors(parents, parent.id)`, the move would close a loop →
  `TreeBreak(ParentInsideAccount(child.name, parent.name), rows=<the
  accounts from parent up to, not including, child>, column="parent_id")`.
  `parent == child` is the one-element case.
- **The same answer before or after the write.** Walking up from the parent
  reaches the child only if the parent is inside the child. That holds
  whether or not `child.parent_id` already points at the parent, since the
  walk stops when it reaches the child.

### 8.3 `iban_break`

```python
def iban_break(iban, account_id, accounts):
    wanted = normalise_iban(iban)
    for other in accounts:
        if other.id != account_id and other.iban is not None and normalise_iban(other.iban) == wanted:
            return TreeBreak(DuplicateIBAN(iban, other.iban, other.name),
                             rows=(RowRef("accounts", other.id),), column="iban")
    return None
```

- `accounts` is `list_accounts_service`'s live list, which every caller
  already loads.
- **`normalise_iban` is the one normaliser.** Matching uses it, so the check
  agrees with what mirror pairing treats as the same account.

---

## 9. Undo and redo keep the rules: refusal (e) (issue 150, extended in 148 and 149)

### 9.1 Where it runs

In `operations._revert`, the order becomes:

| Step | Check | Since |
|---|---|---|
| before writing | `GroupNotUndoable`, (a) later touches | UD |
| per step | (d) live unique keys | UD |
| after the steps | (b) direction 1 (undo only), (b) direction 2 | UD |
| after (b) | **(e) tree and IBAN rules** | **150** |
| last | (c) lot replay, when entries were removed or restored | UD |

- **After (b)**, because (b) direction 2 guarantees that every row (e) reads
  through a restored or re-pointed row is live: parents, line accounts and
  rule accounts. Accounts are never retired by a command, so a dead account
  is always an undone creation, and (b) refuses a reference to one. (e) can
  therefore index the live account list without a missing-key branch.
- **Before (c)**, because it is cheaper and names a more specific problem
  than a failed replay.
- **On both undo and redo.** Unlike (b) direction 1, (e) is about what the
  revert brings back or re-points, and both directions do that.

### 9.2 What is checked: only what the revert affects

`_revert` already tracks `restored` (rows whose original action was a
`delete`, now restored) and `repointed` (row → updated columns). It passes
both. `revert_tree_break` derives:

| Rows the revert made live or changed | Checked against |
|---|---|
| a restored `accounts` row with a parent | `cycle_break`, then `parent_break` of its parent |
| an `accounts` row whose `parent_id` it set (**from 149**) | the same |
| a restored `accounts` row with an IBAN | `iban_break` against every other live account |
| an `accounts` row whose `iban` it set (**from 148**) | the same |
| a restored `journal_entries` row (its lines come back with it) | each account its lines post to (`entry_account_ids_service`) must have no live children → `PostingOnParent(name)` |
| a restored `rules` row | its account must have no live children → `RuleOnParent(name)` |

- **Nothing else is read.** When none of these rows is present (a `set-cap`,
  a description edit, a removal-only undo), the function returns `Ok(None)`
  before any query. That is the spec's testable: undoing an unrelated
  `set-cap` works on a ledger that already holds a rule pointing at a parent.
- **One `list_accounts_service`** gives the id map, the `parents` map and the
  children map for every check above.
- **The first break found is reported**, accounts first, then entries, then
  rules, each in id order. This follows UD §7.5: the first refusing category
  is reported, and retrying may surface the next.
- **A pre-existing break on the same account does block.** If the revert
  re-creates a child under a parent that a live rule already targets, the
  revert would leave a rule on a parent in place, which the spec refuses.
  "Only what the revert affects" excludes breaks elsewhere, not breaks the
  revert re-creates.

**Why this list is complete.** Each of the five rules can only be broken by a
row becoming live or by one of these columns changing:

- **Leaf accounts**: a line becoming live, or an account gaining a child.
  Lines are never updated (UD: owned rows), and a child comes from a restored
  account or a `parent_id` change.
- **Rule targets**: a rule becoming live, or its account gaining a child.
  `rules.account_id` is immutable (`update_rule_service` takes only priority
  and note).
- **Buckets**: an account under a bucket-named parent, through a restore or a
  `parent_id` change. The other way would be an account gaining a bucket name
  while it has children, and no group writes a reserved name by update:
  `rename-account` refuses to rename to or from one. A restored bucket-named
  account has no live children, by (b).
- **Cycles**: only a `parent_id` change. A restored account cannot close one,
  because nothing live can point at it while it is dead (b). The walk runs for
  restores anyway, since it is the same code path.
- **IBAN**: an account becoming live, or its `iban` changing.

**What is deliberately not checked on undo: the People partition.** Every
group that sets `parent_id` keeps an account's membership:

- `add-account` creates the account where it is;
- `move-account` refuses to cross;
- the People root can be neither renamed nor moved.

Membership is therefore invariant under every write, so restoring an earlier
`parent_id` restores a placement in the same partition. The spec's list of
undo rules does not include it either.

### 9.3 Slice growth

The watched update columns arrive with the slice that makes them writable, so
every line of (e) is exercised by its own slice's tests:

- **150**: restored accounts (parent and IBAN), entries and rules. No existing
  group updates `accounts.parent_id` or `accounts.iban` (verified: no service
  assigns either), so nothing else is reachable yet.
- **148**: `iban` joins the watched columns.
- **149**: `parent_id` joins, and `cycle_break` gains its first reachable
  case.

### 9.4 Naming the blockers, and the message

```python
# operations._revert, after (b)
broken_res = revert_tree_break(ctx, restored, repointed)
if broken_res.is_err:
    return Result.err(OperationError(str(broken_res.unwrap_err())))
broken = broken_res.unwrap()
if broken is not None:
    written = {*restored, *repointed}
    referrers = [Referrer(row, broken.column) for row in broken.rows if row not in written]
    blockers = _writer_blockers(ctx, referrers, live) if referrers else Ok([])
    ... Err(UndoBlocked(base_id, label, redo, BlockReason.tree, tuple(blockers), str(broken.error)))
```

- **The groups are named the way (b) names them.** For each row in the way,
  `_writer_blockers` takes the newest live group that created it or last set
  `column` on it:
  - entries posted to the parent → the groups that recorded or imported them;
  - children of an account → the `add-account` or `move-account` that put
    them there;
  - live rules → their `apply-rules` group;
  - the account holding the IBAN → its `add-account` or `set-account-iban`.

  A row with no recorded writer is named by table and id, as in UD §7.5.
- **Rows the revert itself wrote are not blockers.** The revert is the
  problem, not them. With no rows left (a bucket parent, for one), the refusal
  has a reason and no groups, like UD §7.3's own-sale case.
- **`BlockReason.tree`**, one value for all five rules. The rule is in
  `detail`, the `AccountError` text, and nothing branches on the reason
  except tests.
- **Message.** `UndoBlocked.__str__` gains a branch: the detail, then the
  blocking groups with their labels, then the usual advice. For example:

  > Cannot undo group 5 (move-account Groceries: Food → Home): Account 'Food'
  > already has postings and cannot become a parent; its postings would be
  > stranded on it, because of group 6 (record 2026-03-05 Corner shop 80).
  > Undo 6 first.

  The implementer settles the wording with `docs/undo.md`.

### 9.5 The spec's testables, traced

| Testable | Refused by | Blocker named |
|---|---|---|
| Move Groceries Food → Home, record to Food, undo the move (149) | `parent_id` re-pointed → `parent_break(Food)`: postings | the `record` group |
| Record to Groceries, undo it, add a child under Groceries, redo (150) | restored entry → Groceries has a child: `PostingOnParent` | the `add-account` of the child |
| Rule on Groceries, retire it by a second apply, add a child, undo the second apply (150) | restored rule → `RuleOnParent` | the `add-account` of the child |
| Savings with `DE89 3704 0044 0532 0130 00`, undo, Spare with `DE89370400440532013000`, redo (150) | restored account → `iban_break` | `add-account Spare` |
| Undo of a `set-cap` on a ledger holding a rule on a parent (150) | not refused: (e) returns before reading | – |

---

## 10. CLI

### 10.1 Commands

| Command | Arguments | Calls | Prints (changed) | Prints (no-op) |
|---|---|---|---|---|
| `rename-account` | `OLD NEW` | `FindAccountId(OLD)`, `RenameAccount` | `Renamed account Groceris to Groceries` | `Account Groceries already has that name; nothing changed` |
| `rename-unit` | `IDENTIFIER NAME` | `FindUnitId`, `RenameUnit` | `Renamed unit ACME to Acme World Equity` (from `after`) | `Unit ACME is already named Acme World Equity; nothing changed` |
| `rename-group` | `OLD NEW` | `FindSplitGroupId`, `RenameSplitGroup` | `Renamed group Trip to Lisbon 2026` | `Group Lisbon 2026 already has that name; nothing changed` |
| `set-account-iban` | `ACCOUNT [IBAN] [--clear]` | `FindAccountId`, `SetAccountIban` | `Set the IBAN of Checking to …` / `Cleared the IBAN of Checking` | `Checking already has that IBAN; nothing changed` / `Checking has no IBAN; nothing changed` |
| `move-account` | `ACCOUNT [PARENT] [--top-level]` | `FindAccountId` (once or twice), `MoveAccount` | `Moved Groceries under Home` / `Moved Groceries to the top level` | `Groceries is already under Home; nothing changed` / `… already at the top level; …` |
| `set-entry-description` | `ENTRY DESCRIPTION` (`ENTRY` an int) | `SetEntryDescription` | `Set the description of entry 12` | `Entry 12 already has that description; nothing changed` |

- **All are `writes=True`**, so a reader device refuses them before their
  bodies run. `_WRITE_ARGV` gains one entry each, which
  `test_write_argv_covers_exactly_the_write_commands` enforces.
- **Exactly one of `IBAN` / `--clear`, and of `PARENT` / `--top-level`.**
  Both or neither gives `click.BadParameter` (exit 2), as `record`'s option
  conflicts do.
- **An empty `IBAN` argument** reaches the use case and is refused with
  `EmptyIBAN` (exit 1). It never clears (spec).
- **Refusals** print `str(err)` and exit 1, as everywhere. A no-op exits 0.
- **Naming follows today's verb-object style.** `cli-command-naming` may
  rename the commands; the reference page (mkdocs-click) picks them up as
  they are.

### 10.2 Where the name-to-id lookup lives

```python
class FindAccountId(UnitOfWork[int, AccountError]):      # accounts.py: AccountNotFoundError(name)
class FindUnitId(UnitOfWork[int, UnitError]):            # units.py: UnitNotFoundError(identifier)
class FindSplitGroupId(UnitOfWork[int, SplitError]):     # splitting.py: SplitGroupNotFound(name)
```

- **In the use-case layer**, because the CLI may not call services. Each sits
  beside its entity's other use cases and wraps the existing
  `get_…_by_name_service`, returning only the id.
- **The CLI resolves, then edits, in two transactions.** If another process
  writes in between, the edit acts on the row the user named when it was
  resolved. It re-validates everything against the ledger inside its own
  transaction, and a row that vanished meanwhile gives `…IdNotFound`.
  `edit-rules` already runs two use cases this way (`PlanRuleFile`, then
  `ApplyRuleFile`).
- **A small CLI helper** turns a failed lookup into a `ClickException` with
  the lookup's own message, such as `Account 'Groceris' not found`.
- **The TUI does not need them**: its rows carry ids.

---

## 11. Errors (`kohle/domain/domain_errors.py`)

| Error | Base | Message (draft; settled with the docs) |
|---|---|---|
| `AccountIdNotFound(account_id)` | `AccountError` | `No account with id 7` |
| `ReservedAccountName(name)` | `AccountError` | `'People' is reserved: kohle finds its own account by that name` |
| `KohleAccountFixed(name, change)` | `AccountError` | `'Unclassified Expense' is kohle's own account and cannot be renamed` (or `moved`) |
| `EmptyIBAN` | `AccountError` | `IBAN cannot be empty` |
| `DuplicateIBAN(iban, held_as=None, holder=None)` (extended) | `AccountError` | Same spelling or no holder: `IBAN <iban> already exists` (**unchanged text**). Otherwise: `IBAN <iban> already exists as <held_as> on <holder>` |
| `ParentIsRuleTarget(parent_name)` | `AccountError` | `Account 'Food' is where a rule sends lines and cannot become a parent; a rule must send lines to a leaf account` |
| `ParentIsBucket(parent_name)` | `AccountError` | `Account 'Unclassified Expense' is one of kohle's buckets and cannot have sub-accounts` |
| `ParentInsideAccount(account_name, parent_name)` | `AccountError` | `Account 'Food' cannot go under 'Groceries', which is inside it` |
| `MoveAcrossPeople(account_name, into)` | `AccountError` | `Account 'Friends' cannot move into People: People decides net worth for every past date` (or `out of`) |
| `PostingOnParent(account_name)` | `AccountError` | `Account 'Groceries' has sub-accounts and cannot hold postings` (undo only) |
| `RuleOnParent(account_name)` | `AccountError` | `Account 'Groceries' has sub-accounts, so no rule can send lines to it` (undo only) |
| `UnitIdNotFound(unit_id)` | `UnitError` | `No unit with id 3` |
| `SplitGroupIdNotFound(group_id)` | `SplitError` | `No split group with id 2` |
| `ImportedEntryDescription(entry_id)` | `JournalError` | `Entry 12 was imported: its description is the bank's and cannot be changed` |
| `BlockReason.tree` | – | §9.4 |

- **Reused unchanged:** `EmptyAccountName`, `DuplicateAccountName`,
  `ParentHasPostings`, `AccountNotFoundError`, `EmptySplitGroupName`,
  `DuplicateSplitGroup`, `SplitGroupNotFound`, `UnitNotFoundError`, and
  `entry_by_id_service`'s `Entry N not found`.
- **Messages name no command.** The guide says how to clear an IBAN, as the
  existing errors leave usage to the docs.
- Each defines `__str__`. The CLI never branches on a type.

---

## 12. Docs

| Slice | Page | Content (checked `console` examples, fictional data) |
|---|---|---|
| 146 | `accounts-and-units.md` | "Fixing a mistyped account" becomes a rename: its first sentence, "A misspelt name is not repaired in place", is now false. Keep the undo-and-re-add example as the alternative for an account nothing uses. Add the reserved names, and what a rename does not reach (§3). `undo.md`'s list of undoable commands gains `rename-account`. |
| 147 | `accounts-and-units.md` (Units), `people-and-splitting.md` (Trips and other groups) | `rename-unit` with the identifier fallback; `rename-group`, then `settle-up --group` with the new name. `undo.md` list. |
| 150 | `undo.md` | A new section, "When the tree would break", stating the five rules and two examples: a `redo` of an entry onto an account that has since gained a child, and the IBAN redo. |
| 148 | `accounts-and-units.md` | The IBAN paragraph: uniqueness ignores spaces and case; IBANs feed mirror pairing (correcting today's sentence); `set-account-iban` and `--clear`. `undo.md` list. |
| 149 | `accounts-and-units.md` (Account trees) | `move-account` and `--top-level`; the refusals; the recipe of §16. `undo.md` list. |
| 151 | `recording-entries.md` (beside "Undoing a mistaken entry") | `set-entry-description` with an id from `entries-in-period`; the imported-entry refusal; derived texts such as `Split: …` do not follow. `undo.md` list. |
| 152 | `AGENTS.md`, the guide | §15.3's paragraph; a final pass for any sentence implying fields cannot be edited. |

---

## 13. Tests

The layers are the existing ones: pure tests, use cases against `session` /
`session_factory`, the CLI through `CliRunner`, docs examples, the guards.

### 13.1 Per slice

- **Every edit (146–151)**:
  - success, with the label and one `update` op carrying the before- and
    after-value;
  - **no-op**: no group and `list-operations` unchanged, including the cases
    where a refusal would otherwise apply (a reserved rename to its own name;
    the imported entry's current description);
  - every refusal writes nothing: a snapshot of every table and the group
    count are unchanged;
  - undo and redo through the generic revert;
  - the CLI's messages, its usage errors (exit 2), and a lookup miss.
- **146**: the spec's Goal testable (`balance`, `list-caps`,
  `entries-in-period` under the new name; undo and redo). Undoing a rename
  after the old name has been taken is refused by (d), naming that group.
  Reserved names, both directions, with and without an existing `People`.
- **150**: the four refusal testables of §9.5, plus a bucket child brought
  back by a redo, and the unrelated `set-cap`.
  - **States no command can produce once 149 lands are built below the use
    cases**: a rule on a parent, and a group that put an account under a
    bucket. For the first, rows are written in a raw session. For the second,
    the test runs `add_account_service` in its own labelled unit of work, as a
    group from before 149 would have been recorded. Otherwise 149's new
    `add-account` refusals would break 150's tests.
- **148**: the normalised clash on both commands; respelling one's own IBAN is
  allowed; undo and redo of `set-account-iban` refused on a clash.
- **149**: each move refusal; moving to the top level; the move testables and
  a cycle through undo (move A under B, undo, move B under A, redo the first:
  refused, naming the second move); the recipe (§16); `add-account --parent`'s
  two new refusals.
- **151**: every entry kind — `record`, `record-split`, a reversal, a split, a
  correction, a completion — is editable; an imported cash row and an imported
  trade are refused. A pure test: `is_imported(import_reference(n, r))` holds,
  and `is_imported(uuid4().hex)` does not. Run over the undo oracle's ledger,
  every entry of an `import-statement` group is imported and no other is. That
  test reads labels; production never does.
- **Pure**: `ancestors` on a chain, a root and a pre-existing cycle;
  `cycle_break`; `iban_break`; `Edited.changed`.

### 13.2 Guards that every new write command touches

- **`test_reader.py`**: `_WRITE_ARGV` gains each command in its slice.
- **`test_undo_guarantees.py`**:
  `test_undo_then_redo_restores_every_live_row_after_every_write_command`
  asserts `exercised == set(_WRITE_ARGV) - {"init", "migrate", "undo",
  "redo"}`, and the oracle script must not be edited (`undo_baseline.py`: "Do
  not edit the script without recapturing from pre-feature code"). So the
  first slice that adds a write command (146) breaks it.
  - **Fix, in 146:** after `run_script`, the test runs a short edit script on
    the same ledger, through the same `after` hook. That is one module-level
    list in the test, which each slice extends with its command. The oracle
    and its fixture stay untouched.
- **`test_trail_guards.py`**: `test_the_write_guard_ran_on_every_write_command`
  also requires every write command to be driven (found in 146). It runs the
  same `_EDIT_SCRIPT`, so later slices still extend one list.
- **Write guard** (UD §13.2, autouse) covers the new update services with no
  change. The **DML scan** (UD §13.3) holds: the services assign attributes.
- **Read guard** (`test_live_rows.py`): no new read command, so its
  completeness assertion is unaffected.

### 13.3 Guarantees (152)

- **No regression.** `undo_baseline.txt` and the two older oracles are
  byte-identical. The only allowed differences are the new refusals. Any
  existing undo test that (e) now refuses is listed in the PR as allowed by the
  spec's exception.
- **Crash.** Monkeypatch each update service to raise after its flush. The
  ledger and the group count are unchanged.
- **Reader.** All six commands are refused (from §13.2).

---

## 14. The decision categories

### State and data lifecycle

- **An edit is one `UnitOfWork`**: one SQLite transaction, at most one
  `OperationGroup`, one row and one column. The by-id read, the refusals and
  the write share the transaction. A refusal or a crash rolls back
  everything, including the lazily created group.
- **A no-op writes nothing by construction**: the use case returns before the
  service call (§2.2).
- **Reversible, replayable, auditable.**
  - Every edit is an `update` op with before- and after-values, so the generic
    revert undoes and redoes it with no edit-specific code.
  - `list-operations` shows it, for example `accounts 3: name Groceris →
    Groceries`.
  - Labels keep the names current at the time, and they are history: never
    rewritten (spec Non-Goal).
- **The CLI's lookup and edit are two transactions** (§10.2). Only the id
  crosses between them, and the lookup writes nothing.
- **Undo's (e) is a post-write check inside the revert's transaction** (UD's
  pattern). A refusal rolls the revert back, and no group remains.
- **What must hold after any write or revert**, and where it is enforced:

  | Rule | Enforced by |
  |---|---|
  | leaf accounts | `validate_lines`, `add-account`, `move-account`, (e) |
  | rule targets | `ApplyRuleFile`, `add-account`, `move-account`, (e) |
  | buckets have no children | `add-account`, `move-account`, (e) |
  | no cycles | `move-account`, (e) |
  | normalised IBANs unique | `add-account`, `set-account-iban`, (e) |
  | People partition | `move-account`, and invariant under every write (§9.2) |
  | live unique keys | the partial indexes and (d) |

### Error propagation

- **Infrastructure → services.** `ctx.run`'s `UniqueViolation` becomes
  `DuplicateAccountName` or `DuplicateSplitGroup` through
  `check_if_unique_constraint_failed`, as in the add services. Anything else
  becomes the entity's base error with the text: `AccountError(str)`,
  `UnitError`, `SplitError`, `JournalError`.
- **Services → edit use cases.** Refusals are domain values built in the use
  case. Each use case returns its entity's base error type, with no new error
  unions. `MoveAccount` reads rules through `parent_break`, which wraps a
  `RuleError` as `AccountError(str)`, so the account use cases keep
  `AccountError`.
- **Accounts → undo.** `revert_tree_break` returns a `TreeBreak` value
  (refusal) or `Err(AccountError)` (failure). `operations.py` turns the first
  into `UndoBlocked(reason=tree, detail=str(error))` and the second into
  `OperationError(str)`. It knows neither type beyond `str` and `RowRef`, as
  with `LotError` for (c).
- **Use case → CLI.** `str(err)`, exit 1; argument conflicts exit 2 through
  click.

### Concurrency and ownership

- **Single-threaded per process.** Each use case opens its own session, and
  the context owns its change buffer and label (UD §14).
- **Between the CLI's lookup and edit**, another process may write. The id is
  stable, and the edit re-validates against the ledger as it finds it.
- **SQLite serialises writers.** A write that cannot take the lock returns
  `LedgerBusy`, with nothing changed.
- **Undo's (e) reads inside the revert's transaction**, so it sees the ledger
  exactly as the revert leaves it.
- **Contract for `tui-wiring`.** Edit by the id the row shows. A stale row
  gives `…IdNotFound`; it never edits a different row by name.
- **Reader devices** refuse every edit command before its body runs.

### Reuse

**Used, not rebuilt:**

- `crud_update` and the change capture: no new recording code;
- the lazily created group, for "a no-op leaves no group";
- the generic revert, for every edit's undo and redo;
- refusal (d), for "undoing a rename is refused when the old name is taken";
- refusal (b) direction 2, which makes (e)'s reads safe;
- `_writer_blockers`, `writers_of_service`, `Referrer`, `UndoBlocked`, for
  naming (e)'s blockers;
- `normalise_iban`, `people_account_ids`, `list_accounts_service`,
  `list_rules_service`, `units_by_id_service`, `entry_by_id_service`, and the
  `get_…_by_name_service` lookups;
- `check_if_unique_constraint_failed` and the existing duplicate and empty
  errors, with unchanged messages;
- `journal._one_line`, for description labels;
- `test_reader.py`'s registry, the write guard, the docs harness and the
  oracle.

**Introduced for the next piece of work:**

- **`Edited` and the step order of §2.2.** The next editable field, such as
  rule priority if it is ever row-edited, follows the same shape, and the TUI
  binds it the same way.
- **`parent_break`, `cycle_break`, `iban_break`.** Any future command that
  places an account or sets an IBAN calls them. An account-import or
  `debts-and-liabilities` creating liability sub-accounts would.
- **`revert_tree_break`.** A future rule about the tree is added once and
  holds for writes and reverts alike.
- **`import_reference` / `is_imported`.** The one definition of "imported",
  for any later rule that must treat bank rows differently.
- **`Find…Id`.** `qualified-account-paths` changes name resolution in one
  place for every edit command.

### Extension points

| Extension | Seam | Contract |
|---|---|---|
| `tui-wiring` | the six edit use cases | `execute(id, value) -> Result[Edited[V], E]`. One call is one group, and so one undo step. A no-op returns `changed == False`, writes nothing and never refuses. `SetAccountIban`: `None` clears, `""` is refused, so the TUI maps an emptied cell to `None` deliberately. `MoveAccount`: `None` is the top level. |
| `cli-command-naming` | the six commands, and the label strings | As UD §14: renaming updates the labels, and old groups keep theirs. |
| `qualified-account-paths` | `FindAccountId` | The only place an edit command turns text into an account id. The reserved names stay bare. |
| A new tree or IBAN rule | `parent_break` / `revert_tree_break` | Added once, it applies to `add-account`, `move-account` and every undo and redo. |
| A new editable column that a tree or IBAN rule depends on | `revert_tree_break`'s watched columns | Watch the column, or the undo of its edit is unchecked. |
| Plugins | **none, deliberately** | Edits are closed: one use case per field (spec). |

### Build vs. buy

| Component | Decision | Evaluated, and why not |
|---|---|---|
| Recording, undo, redo of edits | **Reuse** the UD trail and revert | – |
| IBAN normalisation | **Reuse** `normalise_iban` | **schwifty** (IBAN parsing and validation) normalises the same way but validates checksums, which is a spec Non-Goal. A second normaliser beside the one matching uses could disagree with mirror pairing. |
| Cycle detection | **Build** `ancestors` (a few lines, pure) | `descendant_account_ids_service`'s recursive CTE answers "is P inside C" but not the path between them, which (e) needs to name the moves that made the loop. Using the CTE for moves and a walk for undo would be two definitions. |
| Mutually exclusive CLI arguments | **Build**: two `BadParameter` checks, as `record` does | **click-option-group** is a new dependency for two checks. |
| Name-to-id lookup | **Build**: three six-line use cases | – |
| Imported-entry recognition | **Build**: one predicate on the existing reference | A `source` column needs a migration, and the spec expects none. Its backfill would use this same predicate. |

### Abstractions introduced

| Abstraction | Forcing problem |
|---|---|
| `Edited[V]` | Six use cases must report the stored value and whether anything changed: the CLI prints it, and a no-op must say so. `tui-wiring` binds every column to one result shape. |
| `FindAccountId`, `FindUnitId`, `FindSplitGroupId` | The spec keys edits by id and has the CLI resolve names first. The app layer may not call services. |
| `BUCKET_NAMES`, `KOHLE_ACCOUNT_NAMES` | Rename, move, `parent_break` and (e) share the lists. |
| `TreeBreak` | One rule check serves commands, which need the error, and undo, which also needs the rows in the way to name groups. |
| `parent_break`, `cycle_break`, `iban_break`, `ancestors`, `revert_tree_break` | The spec requires the same rules in `add-account`, `move-account`, `set-account-iban` and every revert (§8). |
| `import_reference`, `is_imported` | The recogniser must agree with the producer. IP §10 (Abstractions introduced) declined a helper while the form had one user; it now has two. |
| Per-field update services and by-id reads | Only services touch a session. The precedent is one service per purpose, mapping its own unique violation. |
| `posted_entry_ids_service` (replacing `account_has_postings_service`) | Undo names the groups that posted to a parent. One query serves both uses. |
| `entry_account_ids_service` | (e) needs the accounts of restored entries' lines in one query, not one per entry. |
| The new errors, `DuplicateIBAN`'s two fields, `BlockReason.tree` | Distinct refusals with messages. The two fields name the clash only when the spelling differs, so the exact-duplicate text is unchanged. |
| `--clear`, `--top-level` | The spec requires an explicit option for clearing; a missing parent must not silently mean top level (Alternatives rejected). |

**Deliberately not introduced:**

- a base class or template for the edit use cases;
- a generic "set any column" use case (spec Non-Goal);
- a `source` column on entries;
- a stored marker for kohle's own accounts (spec Non-Goal);
- one `BlockReason` per tree rule;
- a People-partition check in undo (§9.2);
- a pre-check of name uniqueness;
- warnings after a rename (spec Non-Goal);
- normalising stored IBANs (spec Non-Goal).

### Alternatives rejected

| Rejected | Why |
|---|---|
| **(e) as a full-ledger before/after diff** (scan every rule before the revert and after, refuse on new violations) | Two full scans per undo, including `set-cap`. To stop a pre-existing violation on the same parent masking a new one, violations must be keyed per line and per rule, and then it is §9.2's check run over the whole ledger. The spec frames the check as the rows the revert touches. |
| (e) only for the groups this feature adds | The spec requires every kind of group, and three of its examples (`record`, `apply-rules`, `add-account`) are existing groups. |
| (e) naming no groups, only the rule | Every other refusal names its blockers, and `docs/undo.md` teaches "undo the blockers first". In testable 1, "undo the record first" is the fix. |
| (e) before (b), or after (c) | Before (b) it could read an undone row. After (c) a replay failure would hide the more specific tree reason, and the replay is the costlier check. |
| One `BlockReason` per rule | Nothing branches on the reason, and the detail names the rule. |
| Recognising an import by its classification | Broker trades have none. |
| Recognising an import by its group's label | Labels are never parsed (UD §15.1), and pre-feature groups have none. |
| Recognising an import by a non-null counterparty | Cash rows may lack one, and trades always do. |
| `":" in reference` alone | It works today, but `{digits}:` states the form `import_reference` writes, and a test pins the round trip. |
| Name-keyed edit use cases (`execute(name, value)`) | The spec keys by id, the TUI holds ids, and names change under these very edits. |
| The CLI resolving names from `ListAccount` in the app layer | It loads every account to find one, ORM rows cross the session, and there is no list use case for split groups. |
| Lookup and edit in one transaction (a composite use case or a CLI-built closure) | It needs by-name variants or the app layer touching contexts. The race it closes is benign (§10.2). |
| `move-account ACCOUNT` with no parent meaning the top level | A forgotten argument would silently move an account. |
| `move-account ACCOUNT --parent P` (as `add-account`) | Edits take the new value positionally, as `reclassify ENTRY ACCOUNT` and `set-cap` do. `--top-level` mirrors `--clear`. |
| Clearing an IBAN with `""` or `-` | The spec forbids an empty string, and `-` is a valid if odd IBAN text. |
| Reusing `set_columns_service` for edits, or one `update_account_service(**values)` | The revert's generic writer maps errors to `OperationError` and knows no domain refusals. A many-column service needs sentinels and loses the per-column error mapping. |
| Services taking the loaded entity instead of an id | It breaks the precedent every update service follows, for one saved identity-map lookup. |
| `session.get` for the use case's by-id read | It can return a soft-deleted row from the identity map without a query (§2.4). |
| Running `add-account`'s new checks after the insert, to keep double-fault messages exactly | One more code path and a transient group to roll back, for inputs that break two rules. The spec's exception covers the new refusals (§17 G3). |
| Refusals before the no-op check | A committed but unchanged TUI cell would raise an error, and the spec's reserved-name case already puts the no-op first. |
| `Edited` with only `changed: bool` | The CLI needs the stored value (the unit-name fallback), and `before` costs nothing. |
| One result dataclass per module | Six copies of one shape, and the TUI binding would not be generic. |
| Storing IBANs normalised | The spec says stored as typed. |
| A People check in (e) | Membership is invariant under every write (§9.2), so the check could never fire. |
| The issues' order, move-account before the undo check | §15.1. |

---

## 15. Slice order and issue changes

### 15.1 Recommended order

**146 → 147 → 150 → 148 → 149 → 151 → 152.**

- **150 before 149.**
  - The spec says so: "slice 4 needs slice 3: a move without the undo check
    would make broken reverts common." Shipping 149 first opens a window where
    undoing a move puts a child under a parent with postings (testable 1) and
    nothing refuses it.
  - 150 does not need moves. Its restore paths (entries, rules, accounts) are
    reachable today, and fix three ways existing groups already break the
    ledger. The parent re-point path joins with 149 (§9.3).
- **150 before 148, too.**
  - The spec's slice order has IBAN (2) before the undo check (3) and accepts
    that slice standing alone. Putting 150 first costs nothing and closes the
    same kind of window for IBANs: without (e), undoing a `set-account-iban`
    can restore a normalised clash.
  - It also lets 148 keep its own undo criterion. 148 adds `iban` to (e)'s
    watched columns and tests it.
- **146 first**, because it sets the shape the others copy: `Edited`, the step
  order, the lookups, and the `test_undo_guarantees` extension.
- **147 second**: independent, and it repeats 146's pattern twice.
- **151 is independent** and stays where the spec put it.

The spec's own numbering (148 before 150) would also satisfy its one stated
dependency. It needs 148's undo criterion moved to 150, and it leaves the IBAN
window open between them.

### 15.2 Issue files that need changing (not edited here)

| Issue | Change |
|---|---|
| **150** | **Dependencies**: "Depends on 148 and 149" becomes none within the feature; it lands third. **Remove** "Move Groceries from Food to Home, record to Food, then `undo` the move: refused" → 149. **Replace** "Record to Food, `undo`, move Groceries under Food, then `redo`: refused" with the spec's version, "Record to Groceries, `undo`, add a child under Groceries, then `redo`: refused"; the move version → 149. **Narrow** "…give a bucket a child, create a cycle, or leave two live accounts with the same normalised IBAN": a cycle can only come from a re-pointed parent, so → 149. **Add** the spec's IBAN testable (Savings / Spare, §9.5) as an explicit criterion. **Add** a note that the `iban` and `parent_id` cases arrive with 148 and 149. |
| **148** | **Dependencies**: "Depends on 146" → "Depends on 146 and 150". Its criterion "Undo or redo of an IBAN change that would restore a normalised clash is refused…" **stays** and is now deliverable within 148. |
| **149** | **Dependencies**: "Depends on 146" → "Depends on 146 and 150". **Add**: "Move Groceries from Food to Home, record to Food, then `undo` the move: refused." **Add**: "Record to Food, `undo`, move Groceries under Food, then `redo`: refused." **Add**: "An undo or redo of a move that would create a cycle, or put an account under a parent with postings, under a live rule's target or under a bucket, is refused, naming the reason, and writes nothing." |
| **146** | **Add**: "`test_undo_guarantees`' every-write-command check covers `rename-account` through an edit run after the oracle script; the oracle is not edited" (§13.2). Each later slice's issue inherits it for its command. Optional, but without it 146 fails that test. |
| 147, 151, 152 | Unchanged. |

### 15.3 `AGENTS.md` (152), proposed paragraph

> Fields are edited in place by one use case per field, keyed by id
> (`execute(id, value)`, returning `Edited`): an account's name, IBAN and
> parent, a unit's display name, a split group's name, and the description of
> an entry that was not imported. Each call is one labelled group, and an edit
> to the current value writes nothing. The tree and IBAN rules (leaf
> postings, leaf rule targets, childless buckets, no cycles, IBANs unique once
> normalised) are defined once in `kohle/use_cases/accounts.py` and checked by
> the commands that place accounts and by every undo and redo.

---

## 16. Issue 149's recipe, checked

The criterion: give an account with entries a child by renaming it, adding a
new parent under the old name, and moving the old account under it.

```console
$ kohle-cli add-account Checking --type asset
$ kohle-cli add-account Groceries
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceries
$ kohle-cli add-account Bakery --parent Groceries          # refused: ParentHasPostings
$ kohle-cli rename-account Groceries "Groceries until April"
$ kohle-cli add-account Groceries
$ kohle-cli move-account "Groceries until April" Groceries
$ kohle-cli add-account Bakery --parent Groceries
$ kohle-cli balance Groceries                              # 80, rolled up
```

| Step | Checks it meets | Result |
|---|---|---|
| `rename-account` | trimmed and non-empty; neither name reserved; the new name not taken | allowed. The entries, caps and rules follow the row by id. |
| `add-account Groceries` | the name is free: the partial unique index sees the renamed row's new name; no parent; no IBAN | allowed. A fresh, empty leaf. |
| `move-account` | not one of kohle's four; neither account in People; `cycle_break`: the new Groceries is not inside the old one; `parent_break(new Groceries)`: no postings, no live rule (the rules still point at the old row's id), not a bucket | allowed. The old account stays a leaf with all its postings. |
| `add-account Bakery --parent Groceries` | `parent_break`: no postings, no rules, not a bucket | allowed |

**It works under the designed checks.** Points the guide should state with
the example:

- **Rules, caps and splits stay with the renamed account,** because they refer
  to it by id. A cap on the new parent covers the whole subtree (budgeting
  sums descendants), so the user may move the cap.
- **`entries-in-period Groceries` now lists nothing.** It reads one account's
  own lines (`query_lines_by_period_service` filters `account_id ==`).
  `balance` rolls up, so it shows the 80.
- **Scripts and rule files that named the old account now name the new
  parent.** A rule file rendered before the rename is refused as stale, since
  a rule names the account. A file without a `base` naming `Groceries` is
  refused by `ApplyRuleFile`'s leaf check once the parent has a child. A
  script recording to `Groceries` is refused by `validate_lines`. All of them
  fail loudly; none posts to the wrong place.
- **Reversible in reverse order**: undo the move ((e): the old parent, here
  none, is fine), then the `add-account` ((b): nothing references it), then
  the rename ((d): the name `Groceries` is free again).
  - Undoing the rename first is refused by (a), because the move touched the
    same row later.
  - Undoing it with the move already undone, but the new account still there,
    is refused by (d), naming the `add-account`.
- **Not for kohle's own accounts**: the rename refuses them, so a bucket cannot
  be given children this way, which is the point of the bucket rule.
- **Works within People** too, for example for a person with entries: rename
  Alice, `add-account Alice --parent People`, move the old one under it. The
  move stays inside the People subtree.

---

## 17. Gaps in the spec and the issues

None of these is decided silently. Each says what this design assumes until
the user answers.

- **G1. Pending remittances are future posting targets that nothing protects.
  Resolved: not refused (user, 2026-12-05).**
  - `complete-remittance` posts to the classification's
    `remittance_account_id` (`remittances.complete_remittance`).
  - Neither `add-account --parent` nor `move-account` refuses to give that
    account a child while a remittance to it is pending. Nor does (e).
  - The spec's lists cover live rules, which a rule-made remittance usually
    still has, but not a pending remittance whose rule was retired.
  - Consequence: completing it later fails loudly with `PostingToNonLeafAccount`
    ("Account id N has children and cannot be posted to directly"). Nothing is
    corrupted, and the user can move the child away.
  - The gap predates this feature: `add-account --parent` has it today.
  - Neither refusal list gains "an open remittance completes into the new
    parent".
- **G2. The no-op check comes before every refusal. Confirmed by the user.** The spec says
  so explicitly only for a reserved rename (§2.2). Reading its general no-op
  rule the same way, these succeed quietly and write nothing:
  - `set-entry-description` on an imported entry with its current text;
  - `move-account People --top-level`;
  - `set-account-iban` with the current IBAN on any account.

  The reason is `tui-wiring`: an unchanged cell must not raise.
- **G3. `add-account` inputs that break two rules may report a different one
  than today. Accepted by the user.**
  - For example, a duplicate name under a parent that a rule targets: today
    `Account X already exists`, now `ParentIsRuleTarget`.
  - Another: a duplicate name together with an exact duplicate IBAN, which now
    reports the IBAN.
  - Every input that breaks one rule keeps today's message (§5.3).
  - Covered by the spec's exception for the new `add-account`
    refusals. §14 rejects the alternative that keeps even these exact.
- **G4. The spec's Goals say a rule file rendered before a rename "is refused
  as stale"; its Facts say only when a rule names the account. Note.** The
  Facts are right: the fingerprint covers rendered names. The guide states
  the conditional form.
- **G5. The accounts guide's IBAN sentence is false today. Note.** It says an
  account IBAN is "not something an import is matched against". Mirror
  pairing uses it. 148 corrects it.
- **G6. "Undoing a rename is refused when a live row has since taken the old
  name" cannot apply to units. Note.** Unit display names are not unique.
  It applies to accounts and split groups, through (d).
- **G7. Issue 150's second move testable differs from the spec's. Resolved by
  §15.2.** The issue has "move Groceries under Food" where the spec has "add a
  child under Groceries". Both are kept: the spec's in 150, the move variant
  in 149.
- **G8. Undoing an edit is blocked by a later edit of the same row. Note.**
  This is refusal (a)'s per-row rule (UD §7.1). After `rename-account` and
  then `move-account` on one account, the rename cannot be undone until the
  move is. The guide's undo page already explains (a), and §16's recipe shows
  the order.
- **G9. Some states (e) must refuse cannot be produced by a command once 149
  lands. Note.**
  - A rule on a parent, and a child under a bucket, from history before this
    feature.
  - Tests build them below the use cases (§13.1). Docs examples cannot show
    them.
- **G10. `test_undo_guarantees` cannot pass after 146 without an extension.
  Resolved by §13.2.** It requires the frozen oracle script to exercise every
  write command.
- **G11. The spec says the user creates `People`; a migration does. Note.**
  Found in 150. `d4a2e6f0b917` seeds `People` in every migrated ledger, so
  `add-account People` is refused there as a duplicate, and the spec's testable
  "on a ledger with no `People` account" arises only in test schemas. The
  reserved-name behaviour is unaffected. The frozen spec is not edited.

- **G12. §7.2 and §12 describe an impossible case. Note.** Found in 151. Split,
  reclassify, mirror and completion start from a classification, which only
  imported cash rows have, so the description they copied can never be edited
  and no later `unsplit-line` can read an edited one. The guide says instead
  that editing a derived entry reaches no other entry.
- **G13. §13.1's oracle test is stated too broadly. Note.** Found in 151. An
  import that pairs a transfer posts a `Mirror:` entry in the same group, with a
  uuid reference. It is editable, as the spec says; the test excludes mirrors
  from the import groups' imported entries.
