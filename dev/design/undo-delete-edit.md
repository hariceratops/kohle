# Design: Undo, delete and edit

Spec: `dev/specs/undo-delete-edit.md` (frozen).
Issues: `dev/issues/137`–`145`.

Precedents, cited by short name:

- **TR**: `dev/design/transfer-rules-and-remittance-pairing.md`
- **MC**: `dev/design/multi-currency-and-fx.md`
- **CC**: `dev/design/complex-classification-rules.md`
- **EC**: `dev/design/expense-classification.md`
- **CD**: `dev/design/cli-documentation.md`

Layering per `AGENTS.md` stays `app -> use_cases -> services ->
infrastructure/domain`. Only services touch a `Session`. Functions return
`Result[T, E]`; domain errors are `Exception` subclasses used as values.

**Upstream state this design assumes.**

- The spec is in `dev/specs/`, so it is treated as frozen. It and the issues
  are untracked in git, and the inbox copy shows as deleted; the move is not
  committed yet.
- The places where the spec or the issues are wrong, underspecified, or
  contradict each other are collected in §16. None is decided silently. The
  user answered them on 2026-11-29, and §16 records each answer; none is
  still open.
- Changes to issue scope are in §15.

---

## 1. Summary of the shape

| Concern | Decision | § |
|---|---|---|
| Group columns | `operation_groups.label` (text, NULL before this feature), `undoes_group_id` (FK to `operation_groups`, not unique), `undoable` (NOT NULL; server default false, so every existing group is not undoable). | 2 |
| Pre-feature groups | Recognised by `undoable = false`, which the migration gives every existing row. `init` also writes `undoable = false`, with the label `init`. Not by `label IS NULL`, because `init` needs a label and must still be refused. | 2.3 |
| After-value column | `operations.after_state`. `state` keeps its name and holds the before-value. | 2.2 |
| How before-values are captured | A `before_flush` listener reads SQLAlchemy attribute history into the transaction context. `crud_update` turns the entity's captured changes into one `Operation` per changed column. Services do not change. | 3 |
| Codec | `model_serde.py` is extended with public `encode_value` and `decode_value(column, text)`, typed by the column. Its two duplicate decoders collapse into `decode_value`, which keeps `""` as `""` and gains a `date` branch. Encoding, and the TUI's use of it, are unchanged. | 3.4 |
| Label | Set by the use case on `ctx.label`. `DbTransaction.execute` copies it onto the group at commit. Format: `<operation> <key arguments>[ (<count> <noun>)]`. It is display text and is never parsed. | 4 |
| Soft delete | A `SoftDeletable` mixin (just `deleted_at`). `Archivable` extends it. The six tables that lack the column gain it. | 5.1 |
| Live-row reads | One `do_orm_execute` listener adds SQLAlchemy's `with_loader_criteria(SoftDeletable, deleted_at IS NULL)` to every ORM select made inside `ctx.run`. Undo opts out with an execution option. Tests that inspect a raw session see every row. | 5.2 |
| Live-only uniqueness | Every unique key on a soft-deletable table becomes a partial unique index `WHERE deleted_at IS NULL`. The constraint names stay the same, and SQLite's `UNIQUE constraint failed: t.c` message is unchanged. | 5.3 |
| Liveness | Derived from the undo links, never stored: a group is live iff no live group undoes it. The *level* is the length of the undo chain: 0 is a write, odd is an undo, even and above 0 is a redo. | 6.1 |
| Targets | Bare `undo`: the newest live level-0 group. `undo GROUP`: that group, if it is live. Bare `redo`: the newest live group of odd level. The command never skips past a refused target. | 6.2 |
| Revert | Ops are walked newest first. create → soft delete; delete → restore; restore → soft delete; a run of consecutive updates on one row → one write of the before-values. Journal lines follow their entry. | 6.3 |
| Refusals | (a) from the trail, before anything is written. (b) in both directions, (c) by lot replay, and the unique-key check (d), all inside the revert's own transaction. Any refusal returns `Err`, and the transaction rolls back. | 7 |
| Use cases | `Undo.execute(group_id=None)`, `Redo.execute()` → `Reverted`; `ListOperations.execute()` → `list[GroupView]`. All live in `kohle/use_cases/operations.py`. | 8 |
| Guards | Read guard: a soft-deleted twin of every row must change no read command's output. Write guard: an autouse fixture checks every `DbTransaction` commit against what was flushed. Plus an AST scan that forbids bulk or Core DML in services. | 13 |
| Migrations | Three: the trail columns (137), the six tables plus slice-2 uniqueness (140), and slice-3 uniqueness (142). | 11 |
| Slice gate | A temporary set of tables whose creates and deletes undo may revert. It grows each slice and is deleted in 144. | 6.5 |

**New files**

| File | Contents | Slice |
|---|---|---|
| `kohle/services/revert_services.py` | `soft_delete_row_service`, `restore_row_service`, `set_columns_service`, `live_referrers_service`, `unique_conflicts_service`, `model_for_table` | 139–141 |
| `<a>_operation_labels.py` | §11 | 137 |
| `<b>_soft_delete_and_live_uniqueness.py` | §11 | 140 |
| `<c>_live_ledger_uniqueness.py` | §11 | 142 |
| `docs/undo.md` | The guide's "Undo and redo" page | 139 |
| `tests/undo_baseline.py`, `tests/fixtures/undo_baseline.txt` | The no-regression oracle, captured from pre-feature code | 137 (first commit) |

**Changed:** `kohle/domain/models.py`, `kohle/domain/domain_errors.py`,
`kohle/infrastructure/crud.py`, `model_serde.py`, `transaction_context.py`, `uow.py`,
`kohle/services/operation_services.py`, `kohle/use_cases/operations.py`,
`lots.py`, every writing use case (one `ctx.label = …` line each),
`kohle/db/schema.py` (`HEAD_REVISION`), `kohle/app/cli/cli.py`,
`tests/conftest.py`, `tests/docs_examples.py`, `tests/test_reader.py`, the two
existing oracle comparisons, `pyproject.toml` (one dev dependency), the guide
pages named in §12 and `dev/docs/migrations.md`.

**The existing patterns this follows.**

- **The `crud_*` decorators are the only place a write is recorded.** The
  design extends them and adds no parallel recorder. Services keep their
  shape: they mutate rows in `ctx.run` and return the entity.
- **The lazily created group** (`record_transaction_step`): a use case that
  writes nothing still leaves no group, and that covers undo too. A refused
  undo rolls back its group with everything else.
- **Post-write check in the same transaction, then roll back** (TR §9.4 and
  §15, "a pre-write simulation duplicates the replay"). Refusals (b) and (c)
  run after the revert is applied and before commit.
- **Soft delete as in `remove_rule_service`**: the naive-UTC `deleted_at`
  stamp, and the row stays in its table.
- **The no-regression oracle captured from pre-feature code** (MC §12.1,
  TR §18.6).
- **Batch-mode migrations whose downgrade refuses what the old schema would
  misread** (`_refuse_if_unrepresentable`).
- **`test_reader.py`'s command registry** (`_WRITE_ARGV`, `_read_argv`) is
  the list of commands the guards iterate, so a new command cannot slip past
  them.

---

## 2. The trail (issue 137, after-value column for 138)

### 2.1 `OperationGroup`

```python
class OperationGroup(base):
    __tablename__ = "operation_groups"
    id: Mapped[int]                      # unchanged
    created_at: Mapped[datetime]         # unchanged; shown as the group's time
    # What the use case did, for people. NULL only on groups recorded before
    # this feature. Never parsed: undo reads the operations, not this.
    label: Mapped[str | None] = mapped_column(String, nullable=True)
    # The group this one reverted. Not unique: undo, redo, undo again gives
    # two undos of the same group, one of them no longer live.
    undoes_group_id: Mapped[int | None] = mapped_column(
        ForeignKey("operation_groups.id", name="fk_operation_group_undoes"), nullable=True)
    # False for groups that cannot be reverted: every group from before this
    # feature (no before-values), and init's. The Python default is for new
    # groups; the server default fills the existing ones at migration.
    undoable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=sa.false())
```

### 2.2 `Operation`

```python
class Operation(base):
    ...unchanged columns...
    field: Mapped[str | None]        # an update's column name; NULL for create/delete/restore
    state: Mapped[str | None]        # an update's before-value, encoded (§3.4)
    after_state: Mapped[str | None]  # an update's after-value, encoded
```

- **`action` gains `restore`**, the inverse of a soft delete. The full set is
  `create`, `update`, `delete` and `restore`. `crud_restore =
  _record_write("restore")` sits beside the other three.
- **`state` keeps its name and means "before".** Renaming it would touch the
  pre-feature rows and the replay brief's vocabulary for no gain.
- **A NULL value is unambiguous.** For an update, `field` is set, and NULL in
  `state` or `after_state` means the column was or became NULL. For the other
  actions both are NULL by rule. A pre-feature update has `field` NULL, which
  is how `list-operations` knows it has no values to show.
- `Operation.__eq__` gains `after_state`.

### 2.3 What "cannot be undone" means

`undoable = false` marks a group as not undoable. Two kinds of group have it:

- **Every group from before the feature**, through the migration's server
  default. Their updates have no before-values (§16.7).
- **`init`'s group.** `PopulateLedger` sets `ctx.undoable = False` and
  `ctx.label = "init"`. `migrate` writes no group at all: migrations run Core
  SQL through Alembic, outside any `DbTransaction`.

**Why a column and not `label IS NULL`.** The spec says pre-feature groups
have no label, and issue 137 says every use case that writes sets one. `init`
writes through a use case and must still be refused, so "has no label" and
"cannot be undone" are different facts and need different columns. A boolean
also keeps the label purely descriptive: a use case that forgot its label
would otherwise make its groups silently un-undoable. The write guard (§13.2)
fails any committed group with no label.

### 2.4 How the context carries it

```python
class DbTransactionContext:
    session: Session
    transaction_group: OperationGroup | None
    transaction_steps: list[Operation]
    label: str | None = None
    undoes_group_id: int | None = None
    undoable: bool = True
```

- `DbTransaction.execute`, on the success path and before it adds the steps
  and commits, copies the three attributes onto `ctx.transaction_group` if
  that group exists. A use case may set the label before or after its first
  write, because the group is created lazily and the label often depends on
  the outcome (the import count).
- **A use case that sets a label but writes nothing leaves no group**, as
  today. `set-cap` with the identical amount is the case that matters.
- The change capture (§3.2) ignores `OperationGroup` and `Operation`, so
  setting the label at commit is not recorded as a write.

---

## 3. Before- and after-values (issue 138)

### 3.1 The problem

`crud_update` records after `fn` returns. By then `ctx.run` has flushed, and
a flush resets SQLAlchemy's attribute history. Services mutate rows they
loaded (`session.get_one(CapEntry, id)`, then `entry.amount = …`), so the
before-value exists only in memory between the assignment and the flush.

Capturing it inside `ctx.run` before its own flush is not enough:

- the test session factories in `tests/conftest.py` keep SQLAlchemy's
  default `autoflush=True` (production passes `autoflush=False`);
- `record_transaction_step` flushes;
- any service that queries after assigning would flush mid-`op`.

### 3.2 The capture

One module-level listener in `transaction_context.py`:

```python
@event.listens_for(Session, "before_flush")
def _capture_changes(session, flush_context, instances) -> None:
    ctx = session.info.get(_CTX)          # set by DbTransactionContext.__init__
    if ctx is None:
        return
    for row in session.dirty:
        if isinstance(row, (Operation, OperationGroup)):
            continue
        state = inspect(row)
        for attr in state.mapper.column_attrs:
            history = state.attrs[attr.key].history
            if history.has_changes():
                before = history.deleted[0] if history.deleted else None
                ctx.note_change(row, attr.key, before, history.added[0])
```

- **`note_change` merges per (table, id, column).** It keeps the earliest
  before-value and the latest after-value, so a column set twice across two
  flushes in one service call records one change.
- **`ctx.take_changes(row) -> dict[str, tuple[before, after]]`** pops the
  row's entry and drops columns whose before equals their after: a value set
  and set back, or `Decimal("200")` over `Decimal("200.00000000")`.
- **`history.deleted[0]` is the loaded value, when there is one.** Every
  service loads the row it updates in the same transaction, and
  `expire_on_commit=False`. A row inserted earlier in the same transaction
  with a column left unset has no old value (an import that adds a
  classification and then mirrors it does this), so the listener records
  `None`, which is what the insert wrote. That is wrong for a column with a
  server default updated this way; the write guard (§13.2) compares each
  recorded before-value with the database row, on the paths the tests run.
- **Session-global listener, routed by `session.info`.** There is nothing to
  register or remove per transaction, and a session with no context (tests
  inspecting rows, migrations) is untouched.

### 3.3 The decorators (`crud.py`)

| Decorator | Records | Captured changes |
|---|---|---|
| `crud_create` | one `create` | discards the entity's, if any |
| `crud_update` | **one `update` per changed column**: `field`, `state = encode_value(before)`, `after_state = encode_value(after)`. **Nothing** when no column changed. | consumes the entity's |
| `crud_delete` | one `delete` | discards the entity's and its owned rows' |
| `crud_restore` (new) | one `restore` | same as `crud_delete` |

- **Owned rows** are the rows reachable through a relationship whose cascade
  includes `delete-orphan`. Today that is exactly `JournalEntry.lines`. One
  helper, `owned_rows(entity)` in `crud.py`, is used both here and by the
  revert services (§6.4), so the model's existing cascade is the single
  statement of ownership.
- **"Nothing when no column changed"** is a small change in behaviour. Today
  an update service that changes nothing (for example `set-group` with the
  same group) records an `update` anyway. Command output is unaffected, and
  `list-operations` may show fewer rows (§16.10).
- `_record_write` stays a factory over the action string. It gains a branch
  for `update` only.

### 3.4 The codec: `encode_value` and `decode_value` in `model_serde.py`

The user chose to extend `kohle/infrastructure/model_serde.py` rather than
add a second module (2026-11-29). It already holds kohle's value conversions;
they become public and correct, and the trail calls them.

```python
# kohle/infrastructure/model_serde.py, module level
def encode_value(value: object) -> str | None               # today's Serializer._convert_to_string, unchanged
def decode_value(column: Column, text: str | None) -> object

# kohle/infrastructure/crud.py
def column_of(table: str, field: str) -> Column              # base.metadata.tables[table].c[field]
```

`column_of` lives in `crud.py`, not in `model_serde.py`, because
`model_serde.py` works on any model and knows nothing of the ledger's
metadata.

| Python type (from `column.type.python_type`) | `encode_value` (unchanged) | `decode_value` |
|---|---|---|
| `None` | NULL | `None` |
| `bool` | `True` / `False` (`str(value)`) | `text.lower() in ("true", "1", "yes")`, as today |
| `int` | `str` | `int` |
| `Decimal` | `str(value)`, exact, keeping its scale | `Decimal(text)` |
| `datetime` | `isoformat()` | `datetime.fromisoformat` |
| `date` | `str(value)`, the ISO date | **`date.fromisoformat` (new)** |
| `Enum` | `.name`, which is what `SqlEnum` stores | `EnumType[text]` |
| `str` | as is | as is; **`""` stays `""` (was NULL)** |

**What changes in `model_serde.py`.**

1. **`""` is kept.** Both decoders turned it into `None`
   (`model_serde.py:348-349` and `:418-419`). `JournalEntry.description`
   defaults to `""`, so the trail could not round-trip it.
2. **A `date` decodes.** Only `datetime` had a branch (`:360`, `:436`), so a
   `Date` column fell through to `target_type(value)` (`:365`, `:442`), and
   `date("2026-01-01")` raises.
3. **One decoder instead of two.** `FlattenedDeserializer._convert_from_string`
   (`:347-365`) and `PlainDeserializer._convert_from_string` (`:417-442`) are
   near copies that already differ (`value == None` against `value is None`).
   Both are deleted, and both deserializers call `decode_value(column, …)`. The
   column is already in scope at their call sites (`:306-312`, `:379-388`, and
   the related key at `:402-405`).
4. **`Serializer._convert_to_string` (`:239-249`) becomes `encode_value`,**
   with an unchanged body, and `Serializer` calls it.

The policy, traversal and `Record` code is untouched. The module's hygiene
issues (repeated imports at `:4` and `:10`, `T` defined twice at `:12` and
`:27`, the unused `from enum import Enum` at `:3`, the commented-out demo
from `:445`) may be cleaned in the same commit; none affects behaviour.

**Why this cannot change the TUI.** The table editor uses only the encode
side:

- `table_controller.py:49` calls `Serializer.serialize`, and `:52`
  `RecordFlattener.flatten`;
- `table_controller.py:41` and `table_edit_policy.py:35` call
  `flattened_columns`;
- `table_editor.py`, `row_adder.py` and `table_controller.py` use the
  `Record` and `SerdePolicy` types.

Edited cells reach the use cases as raw strings (`table_controller.py:66-69`,
`row_adder.py:32-38`), and nothing in `kohle/` or `tests/` calls either
deserializer. Encoding is unchanged, so the editor's output is unchanged.

**Why one codec.** The spec asks for one codec covering Decimal, date,
datetime, enum and NULL. A separate module would leave `model_serde.py`'s
decoder, with both faults, beside a second converter, and the two would
drift.

**Testing.** `tests/test_model_serde.py` walks every column of
`base.metadata` and round-trips a representative value of its
`python_type` through `encode_value` and `decode_value`, plus `None` where
the column is nullable. A column type `decode_value` does not know fails that
test, which is the spec's "every column type in use". It also gives the
module the tests its "todo tests" comment asks for.

---

## 4. The label (issue 137)

### 4.1 Format

`<operation> <key arguments>[ (<count> <noun>)]`. It is one line of plain
text, set in the use case, so the CLI and the TUI show the same thing. It is
never parsed.

| Use case | Example label |
|---|---|
| `PopulateLedger` | `init` (`undoable = false`) |
| `SetSettings` | `set-setting colour=red` |
| `MoveState` | `move-state start BY`, `move-state 2026-06-01 NI` |
| `SetCap` / `EndCap` | `set-cap Groceries 250 from 2026-01-01` / `end-cap Rent from 2026-05-01` |
| `SetSamplingRules` | `set-sampling-rules mid-month: day 10; salary: last workday` |
| `AddAccount` / `AddUnit` / `AddSplitGroup` | `add-account Groceries` / `add-unit X1` / `add-group Trip` |
| `RecordSimpleEntry`, `RecordJournalEntry` | `record 2026-03-05 Corner shop 80` |
| `RecordSplitEntry` | `record-split 2026-03-05 Groceries and gift (3 lines)` |
| `ImportStatement` | `import-statement Checking (42 entries)`, `import-statement Checking, Depot (5 entries)` |
| `ApplyRuleFile` | `apply-rules (1 added, 1 retired, 2 changed)`; also for `edit-rules` (§16.8) |
| `ApplyClassifyRules` | `classify-rules (3 lines)` |
| `Reclassify` | `reclassify 118 → Groceries` |
| `SplitImportedEntry` / `UnsplitEntry` | `split-line 11 (2 shares)` / `unsplit-line 11` |
| `JoinTransfer` / `UnjoinTransfer` | `join-transfer 7 → 3` / `unjoin-transfer 7` |
| `CompleteRemittance` / `UncompleteRemittance` | `complete-remittance 12 (90000 INR)` / `uncomplete-remittance 12` |
| `SetPriceSource` | `set-price-source X1 file X1` |
| `AppendPrices` | `fetch-prices (2 closes)` |
| `Undo` | `undo 5: set-cap Groceries 250 from 2026-01-01` |
| `Redo` | `redo 5: set-cap Groceries 250 from 2026-01-01` |

- **Decimals are the user's input, normalised** (`250`, not
  `250.00000000`). Dates are ISO dates, and `start` is printed as `start`.
- **Undo and redo labels name the base group** (§6.1), the original write,
  and repeat its label. `undoes_group_id` holds the group actually reverted.
  `undo 21`, where 21 is an undo of 5, is a redo of 5 and is labelled
  `redo 5: …`.
- **The arrow is `→`,** as in the spec's example.
- The implementer settles the exact wording with the docs pages, as TR §10
  and MC §6.1 allowed.

### 4.2 Why the use case sets it on the context

- The count in `import-statement Checking (42 entries)` is known only after
  the loop. A `label=` argument to `_run` would need a callable over the
  result, which changes `_run`'s signature for some 60 read-only callers that
  never write.
- Returning the label in every result type would change every use case's
  result.
- `ctx.label = …` is one line inside the closure the use case already has.

**This puts command names in use cases** (TR §10: "Use cases do not know the
names"). The spec mandates it (§16.8).

---

## 5. Soft delete and live rows (issues 140–144)

### 5.1 `SoftDeletable`

```python
class SoftDeletable:
    # NULL while the row is live. Set by rule retirement and by undo; no row is
    # ever physically deleted.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

class Archivable(SoftDeletable):
    created_at: ...   # unchanged
```

`Price`, `PriceBinding`, `Setting`, `SamplingRuleList`, `StateEntry` and
`CapEntry` gain `SoftDeletable`, not `Archivable`: the spec asks only for
`deleted_at`, and a `created_at` would need back-filling for rows whose
creation time is unknown.

### 5.2 Every read is live-only by construction

```python
@event.listens_for(Session, "do_orm_execute")
def _live_rows_only(state: ORMExecuteState) -> None:
    if (
        state.is_select
        and not state.is_column_load
        and not state.is_relationship_load
        and state.session.info.get(_IN_RUN)
        and not state.execution_options.get("include_deleted", False)
    ):
        state.statement = state.statement.options(
            with_loader_criteria(SoftDeletable, lambda cls: cls.deleted_at.is_(None), include_aliases=True)
        )
```

- **This is SQLAlchemy's documented recipe for global filtering**, with a
  mixin as the target. The criteria reach joins, aliases and subqueries.
  They also reach relationship loads, through the option's propagation to
  loaders, which is why relationship loads themselves are skipped above.
- **Scoped to `ctx.run`.** `DbTransactionContext.run` sets
  `session.info[_IN_RUN]` around `op(session)` in a `try`/`finally`. Every
  runtime read goes through a service, and every service reads inside
  `ctx.run`, so every runtime read is filtered. A lazy load that a use case
  triggers later inherits the criteria from its parent query.
- **Not global to every `Session`.** Tests that open a raw session to assert
  a soft delete would stop seeing the row: `test_rule_services.py` line 80
  queries a retired rule and asserts its `deleted_at`, and
  `test_transfer_import.py` line 237 lists retired rules. Migrations use Core
  and are unaffected either way.
- **The opt-out** is `execution_options={"include_deleted": True}`. Only
  `revert_services.py` uses it, to load the rows it restores and to tell an
  undone creation from a retired rule (§7.2). A relationship lazy-loaded from
  a row loaded with the opt-out is unfiltered too, which is exactly what
  restoring an entry's lines needs.
- **It lands once, in 140, for every soft-deletable table.** Before 140 the
  only soft-deleted rows are retired rules, which every rule read already
  filters. So enabling it for accounts, units, entries, lines,
  classifications and splits early changes nothing on any existing ledger.
  The later slices extend the read guard to their tables (§13.1) instead of
  adding filters.
- **Existing explicit `Rule.deleted_at.is_(None)` filters stay.** They are
  redundant now and harmless, and removing them is not this feature's job.
- **Risk to verify first in 140:** column-only selects
  (`session.query(JournalEntry.reference)` in dedup, `query(Price.id)` in
  `price_exists_service`) and `exists()` subqueries built with Core
  `exists()` must also receive the criteria. The read guard covers them. If
  one escapes, that service adds an explicit filter and the guard keeps it
  honest.

### 5.3 Live-only uniqueness

Every unique key on a soft-deletable table becomes a partial unique index:

```python
Index("uq_account_name", "name", unique=True, sqlite_where=text("deleted_at IS NULL"))
```

| Table | Keys | Lands |
|---|---|---|
| `prices` | `uq_price_unit_date` | 140 |
| `price_bindings` | `uq_price_binding_unit` | 140 |
| `settings` | `uq_setting_key` | 140 |
| `state_entries` | `uq_state_entry_effective_from` | 140 |
| `cap_entries` | `uq_cap_entry_account_effective_from` | 140 |
| `accounts` | `uq_account_name`, `uq_account_iban` | 140 (used from 141) |
| `units` | `uq_unit_identifier` | 140 (used from 141) |
| `split_groups` | `uq_split_group_name` | 140 (used from 141) |
| `journal_entries` | `uq_journal_entry_reference`, `uq_journal_entry_reverses` | 142 |
| `journal_lines` | `uq_journal_line_entry_account_unit_side` | 142 |
| `classifications` | `uq_classification_journal_entry`, `uq_classification_mirror_of`, `uq_classification_completion` | 142 |
| `splits` | `uq_split_journal_entry` | 142 |

**Why every key, not just the four the spec names.**

- **Case analysis is error-prone.** `uq_classification_mirror_of` looks safe,
  because a mirror and its classification are deleted together. Yet undoing
  a Savings import soft-deletes a classification that still holds
  `mirror_of_entry_id = T`, so re-importing Savings and absorbing the same
  transfer again would collide with the soft-deleted row. Re-splitting after
  undoing `split-line` collides on `uq_split_journal_entry` in the same way.
  Undoing `uncomplete-remittance` and then reversing again collides on
  `uq_journal_entry_reverses`.
- **The read guard needs it.** It twins every live row as a soft-deleted copy
  (§13.1), so every unique key must ignore deleted rows.
- **The invariant is unchanged where it matters**: at most one live row per
  key.

**Error mapping is unchanged.** SQLite reports a violated column index as
`UNIQUE constraint failed: accounts.name`, the same text as a constraint, so
`check_if_unique_constraint_failed` and every `Duplicate*` error keep
working. `tests/test_accounts.py`'s duplicate-name tests pin it.

**The four spec examples then work by construction:**

- re-import: dedup reads live references (§5.2), and the partial index frees
  the reference;
- the same account name: `get_or_create_account` and `add-account` see no
  live row, and the index frees the name;
- the same close: `price_exists_service` is live-only;
- the same state date: `put_state_entry_service` lists live entries and
  creates a new row.

---

## 6. Undo and redo (issues 139–144)

### 6.1 Liveness and levels (pure, `operations.py`)

```python
@dataclass(frozen=True, slots=True)
class TrailState:
    live: frozenset[int]
    undone_by: Mapping[int, int]    # group -> the live group that reverted it
    level: Mapping[int, int]        # 0: a write; odd: an undo; even > 0: a redo

def trail_state(links: Mapping[int, int | None]) -> TrailState:
    # links: every group id -> its undoes_group_id.
    # Walk ids newest first. An undoer always has a higher id than its target,
    # so a group's liveness is final before its target is reached: a group is
    # live iff no live group undoes it.
```

- **The base** of a group is the level-0 group at the end of its undo chain.
  Reverting any group toggles its base's effect: an undo of odd level removes
  it, and a redo of even level puts it back.
- **At most one live undoer per group.** An undo of a non-live group is
  refused (§6.2), so a second live undoer cannot arise.
- **Derived, not stored.** A stored `undone` flag would have to be rewritten
  on every undo of an undo, and it could disagree with the links.

### 6.2 Choosing the target

| Call | Target | Refusals before anything else |
|---|---|---|
| `Undo.execute(None)` (bare `undo`) | newest live group of level 0 | `NothingToUndo` if none |
| `Undo.execute(g)` | `g` | `GroupNotFound`; `GroupAlreadyUndone(g, undone_by[g])` if not live |
| `Redo.execute()` (bare `redo`) | newest live group of odd level | `NothingToRedo` if none |

Then, for every target:

1. `GroupNotUndoable` when `undoable = false` (pre-feature or `init`).
2. The slice gate (§6.5).
3. Refusal (a) (§7.1).
4. The revert (§6.3), with (d) before each restoring step.
5. Refusals (b) and (c) (§7.2, §7.3).

- **No skipping.** A refused bare `undo` or `redo` reports why and stops. The
  next-older group is never tried (spec).
- **A new write does not clear redo.** Bare `redo` keeps finding the newest
  live undo. Refusal (a) decides whether reapplying it is still safe (spec).
- **After undo then redo, bare `undo` takes the redone write again.** Its
  undo is no longer live, so the write is live and level 0. This is the
  expected stack behaviour, and it is why `undoes_group_id` is not unique.

### 6.3 The revert

The target's operations are walked in **reverse id order**:

| Original action | Revert | Recorded in the new group as |
|---|---|---|
| `create` | soft delete the row and its owned rows | `delete` |
| `delete` | (d), then restore the row and its owned rows | `restore` |
| `restore` | soft delete the row and its owned rows | `delete` |
| a run of consecutive `update`s on the same row | (d) if a unique column changes, then one write setting each `field` to `decode_value(column, state)`, applied newest op first so the earliest before-value wins | `update` per changed column, by the normal capture |

- **One table for undo and redo.** A redo is the revert of an undo group,
  whose operations are `delete`, `restore` and `update`, so the table above
  is complete.
- **Updates on a row are batched, not reverted per column.** Some CHECKs span
  columns: `ck_classification_mirror` ties `kind` to `mirror_of_entry_id`,
  and `ck_cap_entry_end_is_both_null` ties `amount` to `rule`. A per-column
  flush would pass through a state that violates them. One write means one
  flush of the final, valid state.
- **Reverse order handles cross-row keys too.** For example, a group that
  cleared Y's `mirror_of_entry_id` before setting X's is reverted by first
  clearing X's, then restoring Y's. The forward order was valid, so its
  mirror is too.
- **The soft-delete stamp** is the naive-UTC `now`, as `remove_rule_service`
  writes it. It is factored into one function shared by both callers when the
  second one lands.
- **A restored row comes back with its old id and columns,** so undo
  followed by redo restores every live row exactly. Only `deleted_at` on
  non-live rows differs, and nothing reads it.

### 6.4 Revert services (`kohle/services/revert_services.py`)

*Amended while building 139:* `RowRef` is defined in the domain layer
(`kohle/domain/`), not in `revert_services.py`, because `Blocker.row` in
`domain_errors.py` needs it and the domain does not import services. 140 moves
it.

They take a context, never a unit of work (EC §5.2's trap: a nested unit of
work would commit half a revert).

```python
def model_for_table(table: str) -> type[SoftDeletable]          # from base.registry.mappers

@crud_delete
def soft_delete_row_service(ctx, table: str, row_id: int) -> Result[SoftDeletable, OperationError]
@crud_restore
def restore_row_service(ctx, table: str, row_id: int) -> Result[SoftDeletable, OperationError]
@crud_update
def set_columns_service(ctx, table: str, row_id: int, values: Mapping[str, object]) -> Result[SoftDeletable, OperationError]

@crud_retrieve
def live_referrers_service(ctx, table: str, row_ids: Collection[int]) -> Result[list[RowRef], OperationError]
@crud_retrieve
def unique_conflicts_service(ctx, table: str, row_id: int, values: Mapping[str, object]) -> Result[list[RowRef], OperationError]
@crud_retrieve
def undone_targets_service(ctx, refs: Collection[RowRef]) -> Result[list[RowRef], OperationError]

@dataclass(frozen=True, slots=True)
class RowRef:
    table: str
    row_id: int
```

- **Rows are loaded with `include_deleted`** and by primary key.
  `owned_rows(row)` follows the delete-orphan relationships.
- **`live_referrers_service`** walks `base.metadata`'s foreign keys that
  point at `table` and queries each referencing table for live rows. The
  trail's own FKs (`operations.group_id`, `operation_groups.undoes_group_id`)
  are skipped.
- **`unique_conflicts_service`** walks the table's unique indexes and finds
  live rows, other than `row_id`, that hold the same key the row will hold
  after this step.
- **`undone_targets_service`** returns, for each FK target that is not live,
  whether its non-liveness came from undo. That means the newest `delete` op
  on it belongs to a group with an undo link, as opposed to a domain
  retirement (§7.2).

`kohle/services/operation_services.py` gains the trail reads:

```python
list_groups_service(ctx) -> list[OperationGroup]         # ops selectin-loaded, id DESC; ops id ASC
group_links_service(ctx) -> dict[int, int | None]        # every group's undoes_group_id
group_service(ctx, group_id) -> OperationGroup           # with ops
later_touches_service(ctx, after_group_id, rows: Collection[RowRef]) -> dict[int, set[RowRef]]
writers_of_service(ctx, rows: Collection[RowRef], fields: Mapping[RowRef, str] | None) -> dict[RowRef, list[int]]
```

`writers_of_service` returns, for each row, the groups with a `create` op on
it, or an `update` of the named FK column. It is how refusals name their
blockers (§7.5).

### 6.5 The slice gate (temporary, deleted in 144)

`_REVERTIBLE_TABLES: frozenset[str]` in `operations.py`. A group with a
`create`, `delete` or `restore` op on a table outside the set is refused with
`NotUndoableYet(group_id, table)`. Update ops are always revertible from 139:
they need neither the read filter nor (b) or (c).

| Slice | Added to the set | Why not earlier |
|---|---|---|
| 139 | nothing (updates only) | No `deleted_at` on the six tables, no live-only reads |
| 140 | `prices`, `price_bindings`, `settings`, `sampling_rule_lists`, `state_entries`, `cap_entries` | |
| 141 | `accounts`, `units`, `split_groups`, `rules` | They need (b): an account with postings must not vanish |
| 142 | `journal_entries` (with their lines) | They need (c), and line ownership |
| 143 | `classifications` | The import end to end |
| 144 | `splits`; **the gate is deleted** | |

**Why a gate.** Each slice ships complete for its scope (spec: "If later
slices slip, slice 1 stands alone"). Without the gate, a release between 140
and 142 would let undo soft-delete an account that has postings, or an entry
whose lots were sold. With it, such a group is refused with a reason, which
is the honest state of an incomplete feature. Its forcing problem is gone in
144, so 144 deletes it.

---

## 7. Refusals (issues 139, 141, 142, 143)

A refused undo or redo returns `Err(UndoBlocked(...))` and the transaction
rolls back, so it writes nothing and leaves no group. Each refusal names its
blockers by group id and label, newest first. There is no cascade.

### 7.1 (a) A later live group touched the same rows (139)

`touches(g)` is the set of `RowRef(entity_type, entity_id)` of `g`'s
operations. A row's owned lines are covered by their entry, since lines have
no operations of their own.

**Y blocks the revert of X** when all of these hold:

- `Y.id > X.id`;
- `Y` is live;
- `touches(Y) ∩ touches(X) ≠ ∅`;
- and **not** (`Y` is an undo or redo whose `undoes_group_id > X.id`).

The last clause refines the spec's literal rule (§16.3). A live undo of a
group that is itself later than X is one half of a pair that has cancelled
out. Counting it would make X permanently un-undoable: the user would undo
that undo, which reinstates the original blocker, whose undo blocks again.

Checked against the cases that matter:

| Trail (newest last) | Revert | Result |
|---|---|---|
| G sets cap 200→250 | undo G | allowed |
| G, U(G), G3 sets cap 200→300 | redo G (revert U(G)) | refused: G3 |
| G, G2 sets cap 250→300, U(G2) | undo G | allowed: U(G2) undoes G2 > G |
| W 150→200, G 200→250, U(G), U(W) | `undo U(G)` (redo G) | refused: U(W) undoes W < U(G). Without the refusal, G would be put back over a value W's undo already changed. |
| G imports, G2 reclassifies one of its lines | undo G | refused: G2 (issue 143) |

Computed from the trail alone, before anything is written:
`later_touches_service` plus `trail_state`.

### 7.2 (b) References to rows that are no longer live (141)

Checked after the revert, in its transaction, over every row the revert
wrote. It runs in two directions.

1. **Rows the revert soft-deleted** (and their owned rows) must have **no
   live referrer.** `live_referrers_service` finds them. Examples:
   - lines on an account the group added;
   - a split on an entry it imported;
   - a classification whose `mirror_of_entry_id` is a transfer it posted;
   - a classification whose `matched_rule_id` is a rule it created;
   - a cap entry on an account it added.
2. **Rows the revert restored, or whose FK columns it changed,** must not
   point at **a row whose creation has been undone.** A target that is not
   live is fine when it is a domain retirement. A classification keeps
   pointing at its retired rule, as it does today. It is a blocker when the
   newest `delete` on it is in an undo group (`undone_targets_service`).

   For example, after undoing `add-account X`, redoing a group whose rows
   reference X (or undoing the retirement of a rule targeting X) is refused,
   naming the undo of X.

The spec states only direction 1. Direction 2 is the mirror case the spec's
"live row references a row this group created" does not cover (§16.4).

### 7.3 (c) The lot replay (142)

Run after the revert, in its transaction, **only when the revert
soft-deleted or restored a `journal_entries` row**:

```python
replayed = replay_ledger(ctx)    # kohle/use_cases/lots.py, unchanged
```

- **The loaders are live-only (§5.2)**, so the replay sees the ledger as it
  will be. A reversal pair whose reversal was undone replays the original
  normally, which is exactly right (TR §9.5).
- **On `Err(LotError)`**, the blocker is the live group that created the
  failing entry. To get the entry:
  - `UnbalancedOwnMove`, `SecurityMoveWithPeople` and `CurrencyWithPeople`
    already carry `entry_id`;
  - **`LotShortfall` gains `entry_id`.** It is set at its two construction
    sites in `lots.py`, and its `__str__` is unchanged.
- **The testable.** Buy 10, sell 10, undo the buy: the shortfall is on the
  sale's entry, so the refusal names the sale's group.
- **When the failing entry is in the reverted group itself** (a redo of a
  sale whose lots are gone), the refusal says the revert itself would
  oversell and names no other group.
- **Skipped for reverts that touch no entry.** Undoing a cap on a ledger
  whose replay already fails elsewhere must not be refused. "No error
  handling for impossible cases": a revert that touches no entry cannot
  change the replay.
- **A ledger whose replay already fails** refuses every entry revert with
  that failure, naming the group of the failing entry. That is TR §17.3's
  consequence, and here it is the right advice: undoing that group is
  allowed, because the replay then passes (§16.11).

### 7.4 (d) A live row now holds the same unique key (140)

Before each step that makes a row live, or changes a column of a unique
index, `unique_conflicts_service` checks the key against live rows. A
conflict is refused, naming the groups that created the conflicting rows.

The case: undo `add-account X`, add X again (a new row), then redo the first
group. The spec lists no such refusal (§16.5).

**Why a pre-check rather than catching the `IntegrityError`:** after a
failed flush, the session can only be rolled back. `AppendPrices` already
notes this ("after one UNIQUE violation the rest of the transaction fails
with `PendingRollbackError`"), so no blocker could be looked up after it.

### 7.5 Naming blockers, and the order of checks

- (a) is checked before anything is written. If it refuses, it reports every
  group it found.
- (d) runs inside the revert, step by step. (b) and then (c) run after it.
- The first category that refuses is reported, with all of its blockers.
  Undoing those and retrying may surface the next category. That is the
  spec's "undo the blockers first, newest first".
- **Naming.** A referencing row's group comes from `writers_of_service`: the
  group that created the row (for a line, its entry's group), or the newest
  live group that updated that FK column on it.
- **Rows with no recorded writer** were written before the operations table
  existed (replay brief: "whether the real ledger has such rows is
  unchecked"). They are named by table and id instead of by group:
  `Blocker(group_id=None, row=RowRef)`.

---

## 8. Use cases (`kohle/use_cases/operations.py`)

```python
@dataclass(frozen=True, slots=True)
class Change:
    entity_type: str
    entity_id: int
    action: str              # create | update | delete | restore
    field: str | None
    before: object | None    # decoded, typed (§3.4)
    after: object | None

@dataclass(frozen=True, slots=True)
class GroupView:
    group_id: int
    created_at: datetime
    label: str | None
    undoable: bool
    undoes_group_id: int | None
    undone_by: int | None    # the live group that reverted it
    changes: list[Change]

@dataclass(frozen=True, slots=True)
class Reverted:
    group_id: int            # the group this undo or redo was recorded as
    reverted_group_id: int   # what it reverted (its undoes_group_id)
    base_group_id: int       # the write whose effect is now gone or back
    label: str               # the base group's label
    redo: bool               # True when the base's effect is back

class ListOperations(UnitOfWork[list[GroupView], OperationError]):
    def execute(self) -> Result[list[GroupView], OperationError]

class Undo(UnitOfWork[Reverted, UndoError]):
    def execute(self, group_id: int | None = None) -> Result[Reverted, UndoError]

class Redo(UnitOfWork[Reverted, UndoError]):
    def execute(self) -> Result[Reverted, UndoError]
```

- **Frontend-neutral.**
  - One call is one group, and so one undo step.
  - The result says what was reverted, in values a TUI can show.
  - No ORM row crosses the session (EC §6.3).
  - `Undo` and `Redo` share one module-level `_revert(ctx, target_id) ->
    Result[Reverted, UndoError]`; only the target selection differs.
- **The label and link** are set by `_revert` on the context: `ctx.label =
  f"{'redo' if redo else 'undo'} {base}: {base_label}"`, and
  `ctx.undoes_group_id = target_id`.
- **Pure parts** (`trail_state`, target selection, the (a) predicate) are
  module functions over plain data and are tested without a session.

---

## 9. CLI

| Command | `writes` | Arguments | Output |
|---|---|---|---|
| `list-operations` | False | – | §9.1 |
| `undo` | True | `[GROUP]` | `Undid group 5: set-cap Groceries 250 from 2026-01-01`, or `Redid group 5: …` when the revert puts an effect back |
| `redo` | True | – | `Redid group 5: set-cap Groceries 250 from 2026-01-01` |

- `GROUP` is a positive `INT`. Refusals print `str(err)` and exit 1, as
  everywhere.
- **Reader devices** refuse `undo` and `redo` through `writes=True` before
  their bodies run. `test_reader.py`'s `_WRITE_ARGV` gains both entries, as
  `test_write_argv_covers_exactly_the_write_commands` requires.
- **Names** follow today's style. `cli-command-naming` may rename them.

### 9.1 `list-operations`

One row per operation, newest group first and steps in order, as today.
The group columns are filled only on a group's first row:

```
  group  time              label                                       undo          change
-------  ----------------  ------------------------------------------  ------------  ----------------------------------
      6  2026-06-17 09:00  undo 5: set-cap Groceries 250 from 2026-01-01                cap_entries 1: amount 250 → 200
      5  2026-06-17 09:00  set-cap Groceries 250 from 2026-01-01         undone by 6   cap_entries 1: amount 200 → 250
      4  2026-06-17 09:00  set-cap Groceries 200 from 2026-01-01                       cap_entries 1 created
      1  2026-06-17 09:00  init                                         not undoable  state_entries 1 created
```

- **`time`** is `created_at` in local time, `YYYY-MM-DD HH:MM`.
- **`undo`** shows `not undoable` (`undoable = false`), `undone by N` (a live
  undoer), or is blank.
- **`change`:**
  - `<table> <id> created | deleted | restored`;
  - an update: `<table> <id>: <field> <before> → <after>`;
  - a pre-feature update has no values: `<table> <id> updated`.
- **Values are rendered by the CLI:** Decimals normalised (`200`, not
  `200.00000000`), dates ISO, enums by value, NULL as `-`.
- **Table names, not nouns,** are used (`cap_entries 1`, not the issue's
  `cap 12`). A table-to-noun map would need an entry for every future table,
  and the guards would not catch a missing one.
- **"Marks the groups that cannot be undone"** means `undoable = false`. It
  does not mean "currently blocked": that would run (b) and (c) for every
  group on every listing (§16.12).

---

## 10. Errors (`kohle/domain/domain_errors.py`)

```python
class OperationError(Exception)            # an infrastructure failure in trail or revert services, str message
class GroupNotFound(OperationError)        # "No group 42"
class NothingToUndo(OperationError)        # "Nothing to undo"
class NothingToRedo(OperationError)        # "Nothing to redo"
class GroupNotUndoable(OperationError)     # "Group 1 (init) cannot be undone" / "Group 3 was recorded before undo existed and cannot be undone"
class GroupAlreadyUndone(OperationError)   # "Group 5 is already undone by group 6; redo, or undo 6"
class NotUndoableYet(OperationError)       # removed in 144: "Group 7 writes journal_entries, which undo does not cover yet"

class BlockReason(Enum): later_change, referenced, uses_undone, lots, same_key

@dataclass(frozen=True, slots=True)
class Blocker:
    group_id: int | None
    label: str | None
    row: RowRef | None                     # only when no group recorded the row

class UndoBlocked(OperationError):
    group_id: int; redo: bool; reason: BlockReason; blockers: tuple[Blocker, ...]; detail: str | None
    # "Cannot undo group 4 (record 2026-01-10 buy X1 10): without it, group 6
    #  (record 2026-04-01 sell X1 6) sells more than the account holds — <LotError text>. Undo 6 first."

UndoError = OperationError
```

- `ListOperations` moves from `Exception` to `OperationError`.
- `LotShortfall` gains `entry_id` (§7.3), and its message is unchanged.
- Each error defines `__str__`. The CLI never branches on a type.

---

## 11. Migrations (head today: `a9d3c7e1b406`)

| Slice | Migration | Upgrade | Downgrade |
|---|---|---|---|
| 137 | `<a>_operation_labels.py`, down `a9d3c7e1b406` | batch `operation_groups`: `label`, `undoes_group_id` + self-FK, `undoable` NOT NULL server default `0`. `operations`: `after_state` (in place). | drops them; **no refusal** |
| 140 | `<b>_soft_delete_and_live_uniqueness.py`, down `<a>` | `deleted_at` on the six tables. For the six plus `accounts`, `units`, `split_groups`: batch-drop each unique constraint, then create the partial unique index of the same name. | refuses when any of those nine tables has a row with `deleted_at` set; otherwise restores the full constraints and drops the columns |
| 142 | `<c>_live_ledger_uniqueness.py`, down `<b>` | the same swap for `journal_entries`, `journal_lines`, `classifications`, `splits` | refuses when any of those four tables has a row with `deleted_at` set |

- **Downgrade policy:** refuse exactly when the old code would misread the
  ledger.
  - Old code does not filter soft-deleted rows, so they would read as live.
    The full constraints also could not be rebuilt over duplicate keys. Hence
    the refusals in b and c, written as `_refuse_if_unrepresentable`, counting
    before any schema statement.
  - Dropping labels, links and after-values in a changes nothing the old code
    reads, so a does not refuse.
- **Batch mode** for the self-FK and the constraint drops (MC §9). The
  partial indexes are created with `op.create_index(..., unique=True,
  sqlite_where=sa.text("deleted_at IS NULL"))` after the batch.
  `_upgrade_to_head` runs with foreign keys off, so rebuilding `accounts` and
  `journal_entries` under their referrers is safe (CC §2.4).
- **Three, not one per issue.**
  - a carries 138's `after_state`: one nullable in-place column, unused until
    138. TR §12 did the same with `mirror_of_entry_id`.
  - b covers slice 2's tables, including the three 141 uses.
  - c covers slice 3's.

  This is CC §15 item 1's reasoning, one migration per table per feature
  half, applied to the spec's slices.
- **`HEAD_REVISION`** follows each migration.
- **A new rule for future data migrations,** written into
  `dev/docs/migrations.md` in 145: a migration that rewrites existing column
  values must also run `UPDATE operation_groups SET undoable = 0`. Otherwise
  an undo would restore a before-value the migration has since replaced.

---

## 12. Docs

| Slice | Page | Content |
|---|---|---|
| 137 | `recording-entries.md`, `reports.md` | Both existing `list-operations` examples, with `time`, `label`, `undo`. "The first group is `init`" now shows `init … not undoable`. |
| 138 | the same | Examples showing an update's change, `amount 200 → 250` |
| 139 | **`docs/undo.md`** (new; nav: Concepts, after Reports) | The undo and redo section the spec asks for: bare undo, `undo GROUP`, redo, no skipping, (a). The checked example is set-cap 200 → 250, undo → `list-caps` 200, redo → 250. |
| 140 | `budgeting.md`, `reports.md` | A wrong-date cap and a wrong-date state are fixed with `undo` (this replaces "repeating a date replaces that entry" as the fix for a wrong *date*); a bad `fetch-prices` |
| 141 | `accounts-and-units.md` | A typo'd account undone and re-added; the (b) refusal |
| 142 | `recording-entries.md` | A mistaken entry undone; the (c) refusal with a buy and a sale |
| 143 | `import-and-classification.md` | Import into the wrong account, undo, import again |
| 144 | `import-and-classification.md`, `people-and-splitting.md` | When to correct and when to undo: a correction says "it happened, then it was fixed"; undo says "it never happened" |
| 145 | `README.md` roadmap | `undo-delete-edit` moves to done, per the brief rule |

- **Time in checked examples.** `list-operations` prints a time, and the
  harness compares exactly. `tests/docs_examples.py` therefore pins the clock
  for each example with **time-machine**, at `DOCS_TODAY` 09:00, and sets
  `TZ=UTC`. Its module docstring says so. The dev dependency was approved by
  the user on 2026-11-29 (§14, Build vs buy; §16.9).
- **Fictional data only** (AGENTS.md), as in the existing examples.
- **Lazily created shared rows** are explained on `docs/undo.md` (§16.6).
  The first `record` also creates EUR, and the first import creates the
  unclassified buckets, so that group can be undone only once nothing else
  uses them.

---

## 13. Guards

### 13.1 Read guard: soft-deleted twins (140, extended in 141–144)

`tests/test_live_rows.py`:

1. Build a ledger by running `tests/undo_baseline.py`'s script, which
   exercises every command with realistic rows.
2. Capture the output of every read command in it.
3. For every soft-deletable table in scope, insert a **soft-deleted twin of
   every live row**: same columns, new id, `deleted_at` set. Owned lines are
   twinned with their entries. The tables where the latest row wins
   (`sampling_rule_lists`, `prices`, `state_entries`, `cap_entries`) also get
   a newer soft-deleted row with different values, because a verbatim twin
   would read the same.
4. Re-run the read commands. Every output must be byte-identical.

The scope grows by slice: the six tables in 140; accounts, units, split
groups and rules in 141; entries and lines in 142; classifications in 143;
splits in 144. In 145, the test asserts that the scope equals every
`SoftDeletable` mapper.

- **What it catches.** An unfiltered name lookup raises
  `MultipleResultsFound`. An unfiltered balance doubles. An unfiltered
  "latest" reads the ghost. Any of these changes the output.
- **Completeness.** Its read list must equal every ledger-opening
  `writes=False` command in the CLI registry. That is asserted the way
  `test_reader.py` asserts `_WRITE_ARGV`.
- **Writes that read** (dedup, get-or-create, `price_exists`) are covered by
  the spec's testables, which redo each action from scratch after an undo.

### 13.2 Write guard: every write recorded with its before-values (137 labels, 138 values)

An autouse fixture in `tests/conftest.py` wraps `DbTransaction.execute` for
the whole suite:

- A `before_flush` listener on that transaction's session records:
  - every new row;
  - every dirty row's changed columns, with the before-value **read from the
    database row** by a separate select, independently of the production
    capture;
  - every row in `session.deleted`.
- After `execute` returns, the fixture asserts:
  - **no physical delete;**
  - every new row has a `create` op, except owned lines whose entry has one;
  - every changed column has an `update` op with `field` set, `state` equal
    to the encoded database before-value and `after_state` equal to the
    encoded new value;
  - every `deleted_at` change is a `delete` or `restore` op, or belongs to an
    owned row of one;
  - every committed group has a non-null label.
- **Violations are collected and asserted after `execute` returns,** not
  raised inside the use case. The broad `except` in `execute` would turn an
  assertion into an `Err` the test might ignore.

Because it is autouse, every existing test that writes exercises it. That
covers every write path the suite reaches, which is far more than a
dedicated test could enumerate.

### 13.3 No unrecorded DML (138)

`tests/test_trail_guards.py`, an AST scan in `test_price_guards.py`'s style,
fails if `kohle/services/*.py`:

- imports `insert`, `update` or `delete` from `sqlalchemy`;
- calls `.update(` or `.delete(` on a `session.query(...)` chain;
- calls `session.delete(`;
- or passes anything other than a `select` or the existing `PRAGMA` text to
  `session.execute(`.

Bulk and Core DML bypass flush events, so §13.2 cannot see them. This scan
closes that gap.

---

## 14. The decision categories

### State and data lifecycle

- **Units of work.** An undo or a redo is one `UnitOfWork`, which is one
  SQLite transaction and one `OperationGroup`. Reading the trail, the
  refusals, the revert and the post-checks all happen inside it. A refusal
  or a crash rolls back everything, including the lazily created group (spec:
  all or nothing). 145 tests a fault injected on a revert service's second
  call.
- **Soft deletes only.** Reverting a create sets `deleted_at`, and no code
  path issues a physical delete. The write guard (§13.2) fails one.
  Classifications, the ML labels, are never destroyed (spec, conflict C).
- **Reversible, replayable, auditable.**
  - Every revert is itself a recorded group, and reverting it is a redo.
  - Undo followed by redo restores every live row exactly: same ids, same
    columns (§6.3).
  - The trail is append-only. Groups and operations are never updated after
    commit, and the label and link are written at commit.
- **What must hold after a revert, and where it is checked:**
  - no live row references an undone creation (b);
  - the lot replay passes (c);
  - no two live rows share a unique key (d, plus the partial indexes);
  - nothing later depends on the reverted rows' current values (a).
- **Existing corrections are unchanged.** `reclassify`, `split-line`,
  `join-transfer` and the rest still append adjusting entries and set
  `corrected`. Undo of their groups is the generic revert.
- **Not covered: semantic dependencies without a shared row or an FK.**
  Prices fetched through a binding stay when the binding's creation is
  undone (§16.13).

### Error propagation

- **Infrastructure → services.** `ctx.run` turns SQLAlchemy failures into
  `InfrastructureError`, `UniqueViolation` or `LedgerBusy`, unchanged. Trail
  and revert services wrap them as `OperationError(str)`, so nothing above
  them sees SQLAlchemy.
- **The capture listener does not fail.** It reads attribute history, and
  any exception would surface through `ctx.run`'s existing broad catch, which
  is the documented override.
- **Services → use case.** Refusals are domain values built in
  `operations.py` from service results.
  - The lot replay's `LotError` is wrapped as `UndoBlocked(reason=lots,
    detail=str(err))`. Its type does not leak, and its text is kept.
  - `operations.py` knows lots only through `replay_ledger`'s `Result`, and
    other tables only through `RowRef` and metadata. It never names a model.
- **Use case → unit of work.** An `Err` rolls the transaction back.
- **CLI.** It prints `str(err)` and exits 1. `GROUP` that is not an integer
  exits 2 through click.
- **Decoding cannot fail** on values the codec wrote. A corrupt trail is not
  handled: there is no such writer.

### Concurrency and ownership

- **Single-threaded per process.** Each `kohle-cli` command opens one
  session.
- **The context owns its mutable state:** the change buffer, the label, the
  link and `undoable`. Every one is local to one transaction.
- **The two listeners are stateless.** They find their context through
  `session.info`, which belongs to one session, and sessions are not shared
  across threads.
- **Processes are serialised by SQLite's locking** and the busy timeout. A
  deferred transaction that cannot upgrade to a write returns `LedgerBusy`
  ("nothing was changed, try again").
- **Undo re-reads the trail inside its own transaction,** so a concurrent
  writer's group is either fully visible to the target selection and to (a),
  or not at all.
- **Bare `undo` targets "the newest" at execution time.** A frontend that
  shows the user a target before acting (the TUI) must call
  `Undo.execute(group_id)` with that id, so a write landing in between is not
  undone by mistake. This contract is recorded for `tui-wiring`.
- **Reader devices** refuse `undo` and `redo` before their bodies run.

### Reuse

**Used, not rebuilt:**

- the `crud_*` decorators, extended in place;
- `model_serde.py`'s value conversions, made public as `encode_value` and
  `decode_value` and corrected (§3.4);
- the lazily created `OperationGroup`;
- `UnitOfWork` and `DbTransaction`;
- `lots.replay_ledger`, as (c), and TR's in-transaction post-check pattern;
- `remove_rule_service`'s soft-delete stamp;
- the model's own delete-orphan cascade, as the statement of ownership;
- `base.metadata`'s foreign keys and indexes, for (b) and (d);
- `check_if_unique_constraint_failed`, with unchanged messages;
- `_refuse_if_unrepresentable`;
- `test_reader.py`'s command registries, for both guards;
- `test_price_guards.py`'s AST-scan style;
- the oracle pattern and the docs harness.

**Introduced for the next piece of work:**

- **`SoftDeletable` and the live-only listener.** A future table becomes
  live-only by inheriting the mixin.
- **The generic revert services.** A future "delete" or "retire" of any row
  is `soft_delete_row_service`.
- **Public `encode_value` and `decode_value`.** Once the TUI is wired, its
  edit path can decode typed cells through them instead of passing raw
  strings to use cases. Replay could ship values through them if it ever
  needs to.
- **`trail_state`.** It is the TUI history screen's data, with `GroupView`.
- **The write guard.** It is what keeps replay honest: the replay brief's
  "every future write path must stay audited".

### Extension points

| Extension | Seam | Contract |
|---|---|---|
| A new table | `SoftDeletable`; unique keys as partial indexes; writes through `crud_*` | Undo, the filter, (b) and (d) cover it with no change to `operations.py`. The read guard's completeness assertion and the write guard fail until it complies. |
| `tui-wiring` | `Undo`, `Redo`, `ListOperations`, `Reverted`, `GroupView` | One call is one step. Pass explicit group ids for any previewed target. |
| `cli-command-naming` | the CLI, and the operation names in labels | Renaming updates the label strings. Old groups keep their old labels as history. |
| `audit-trail-replay-and-handshake` | `Operation` rows | Unchanged: replay still ships current rows (spec, conflict A). `after_state` is available but not required. |
| Data migrations | `operation_groups.undoable` | A migration that rewrites existing values marks every existing group not undoable (§11). |
| Plugins | **none, deliberately** | Undo is closed: generic over tables, not over behaviours. |
| Cascading undo | **none, deliberately** | Spec Non-Goal. The refusals name the groups a cascade would revert. |

### Build vs. buy

| Component | Decision | Evaluated, and why not |
|---|---|---|
| Change capture | **Buy**: SQLAlchemy attribute history in a `before_flush` listener, the library's own versioning-recipe mechanism | **sqlalchemy-continuum** adds a shadow `_version` table per model plus a transaction table. It would duplicate the existing trail, which the user designed for this. Its revert is per object, with no group atomicity and no refusals. **SQLite triggers** writing an audit table cannot know the group or label without connection state, and they also fire inside migrations. The **SQLite session extension** (changesets) is not exposed by Python's `sqlite3`; the replay brief marks APSW as unverified. |
| Codec | **Extend** `model_serde.py` (§3.4) | A **separate codec module** would leave `model_serde.py`'s decoder, with both faults, beside a second converter, against the spec's "one codec". **JSON with a custom encoder** still needs type-directed decoding, which the column already gives, and it would quote every value shown by `list-operations`. |
| Live-only reads | **Buy**: SQLAlchemy's `with_loader_criteria` | **sqlalchemy-easy-softdelete** rewrites Core statements globally. It is a new dependency for what SQLAlchemy documents in about 15 lines, and it cannot be scoped to `ctx.run`. |
| Live-only uniqueness | **Buy**: SQLite partial indexes, through `sqlite_where` | – |
| Lot check | **Reuse** `replay_ledger` | – |
| Revert engine | **Build** | No library reverts kohle's trail. |
| Docs clock pin | **Buy**: **time-machine** (dev only; approved by the user, 2026-11-29) | **freezegun** cannot freeze `OperationGroup.created_at`. The column default holds a reference to the real `datetime.utcnow`, captured at import, and freezegun patches module names, not the class. time-machine patches at the C level. |
| CLI, tables | **Buy**: click, tabulate (existing) | – |

### Abstractions introduced

| Abstraction | Forcing problem |
|---|---|
| `operation_groups.label` | The spec requires a label per group. |
| `operation_groups.undoes_group_id` | Undo is a recorded group linked to what it reverted (spec). Liveness derives from it. |
| `operation_groups.undoable` | `init` has a label and must be refused, so "has no label" cannot mean "cannot be undone" (§2.3). |
| `operations.after_state`, the `restore` action, `crud_restore` | The spec's after-value. A soft delete's inverse must be recordable, so redo is generic. |
| The `before_flush` capture and `take_changes` | Before-values exist only between assignment and flush (§3.1). |
| `owned_rows` | Lines are written and reverted with their entry (spec). The decorators and the revert services both need it. |
| Public `encode_value` and `decode_value` in `model_serde.py`; `column_of` in `crud.py` | The trail encodes and decodes one value per column, by its type (spec: one codec). The private, duplicated converters could not be called per column. |
| `SoftDeletable` | Six tables gain only `deleted_at`, and the live-only criteria need one target class. |
| The `do_orm_execute` listener, `include_deleted`, `_IN_RUN` | Every read live-only (spec) without editing every query. Scoping it keeps tests' raw inspection working. |
| Partial unique indexes | Uniqueness on live rows only (spec). |
| `TrailState`, `trail_state` | Liveness and level are derived from the links, for target selection, (a) and `list-operations`. |
| `revert_services.py`, `RowRef`, `model_for_table` | The revert is generic over tables. Only services touch a session. |
| `GroupView`, `Change`, `Reverted` | ORM rows cannot cross the session, and the spec requires that undo returns what it reverted. |
| `UndoBlocked`, `Blocker`, `BlockReason` and the other errors | Distinct messages that name blockers. Nothing branches on them except tests. |
| `LotShortfall.entry_id` | (c) must name the sale's group. |
| `_REVERTIBLE_TABLES` (temporary) | Intermediate slices must not revert what they cannot check (§6.5). Deleted in 144. |
| The three guards | Spec testing requirements; §13. |

**Deliberately not introduced:**

- a stored `undone` flag;
- a redo stack;
- a table-to-noun display map;
- a row-snapshot column;
- per-table revert handlers;
- a `delete` or `edit` command (spec: no new per-operation commands);
- a mirror-window or undo-depth setting;
- a `--limit` on `list-operations`.

---

## 15. Alternatives rejected, and issue mapping

### 15.1 Alternatives rejected

| Rejected | Why |
|---|---|
| Per-operation domain compensations (the replaced brief) | The user rejected them: undo is generic, driven by the trail. |
| Physical delete on revert | The spec forbids it, and it would destroy ML labels (conflict C). |
| A whole-row before-image in `state` | The spec asks for one operation per changed column. It also bloats the trail and blurs the replay brief's line. |
| Services passing their own old values to the decorator | Every update service would change, and the copies drift. The capture sees what was actually flushed. |
| Capturing in `ctx.run` before its flush | It misses autoflush (test sessions), the group flush and any flush inside `op` (§3.1). |
| Reading the before-value from the database in production | One extra select per updated row, for a case history already covers. The write guard does it independently instead. |
| `label IS NULL` as the not-undoable marker | `init` (§2.3). |
| Label as a `_run` argument, or carried in the result | §4.2. |
| Parsing labels for anything | Labels are display text. The operations are the data. |
| An explicit `deleted_at IS NULL` in each read service | Dozens of queries, many with joins, where one omission is silent. The read guard would be the only defence. |
| The live-only listener on every `Session` | It hides soft-deleted rows from tests' raw inspection and breaks `test_rule_services.py` and `test_transfer_import.py` (§5.2). |
| Live-only uniqueness only on the spec's four keys | The `mirror_of`, split and reversal collisions (§5.3), and the read guard's twins. |
| `undoes_group_id` UNIQUE | Undo, redo, undo again makes two undos of one group. |
| Bare `undo` after a redo targets the redo group | The spec excludes undos from bare `undo`. Targeting the base gives the same effect with the expected label. |
| Refusal (a) as literally worded | It deadlocks (§7.1, §16.3). |
| Per-column conflict detection for (a) | The spec says entity, and the conservative rule is safer. |
| Simulating the revert before writing, for (b) and (c) | It duplicates the replay and the FK walk. A post-write check in the transaction is exact and rolls back (TR §15). |
| Catching the unique violation for (d) | The session is unusable after a failed flush (§7.4). |
| Reverting update ops one column at a time | Multi-column CHECKs (§6.3). |
| Running (c) on every revert | It would refuse a cap undo on a ledger whose replay already fails elsewhere. |
| Pre-creating EUR, the buckets and `Pending Remittances` at `init` | It changes `list-accounts` and `list-units` on every new ledger (TR §15 rejected the same for the pending bucket). The user chose lazy creation (§16.6). |
| A runtime refusal of unrecorded writes at commit | Defensive code for a case the write guard rules out across the suite. |
| A check that the current value equals `after_state` before reverting an update | Under (a) and the write guard it always holds. The one exception, a data migration, gets the `undoable = 0` rule (§11). |
| A separate codec module beside `model_serde.py` | Two value converters that drift, with `model_serde.py`'s faulty decoder left in place; the spec asks for one codec (§3.4). |
| freezegun for the docs clock | §14, Build vs buy. |
| One migration per issue | Seven table rebuilds where three suffice (§11). |

### 15.2 What lands where

| Issue | Lands |
|---|---|
| 137 | **First commit: the no-regression oracle** `tests/undo_baseline.py` and its fixture, captured from pre-feature code. Its script covers every ledger-opening command, including the transfer and remittance ones the two existing oracles predate, and leaves out `list-operations`. **Second commit:** `test_multi_currency_regression.py` and `test_transfer_regression.py` compare every block except `list-operations` (spec: its output may change). Then migration a; the model columns; the context attributes; `DbTransaction` copying them; a label in every writing use case; `init` not undoable; `ListOperations` → `GroupView`, changes as `created` / `updated` without values; CLI `list-operations`; the docs harness clock pin; the write guard's label assertion; docs. |
| 138 | The capture listener; the per-column `crud_update`; `model_serde.py`'s public `encode_value` and `decode_value` (§3.4) and the round-trip test; `list-operations` showing values; the write guard (§13.2) and the DML scan (§13.3); docs. |
| 139 | `trail_state`, target selection, (a), `_revert` for update ops, `set_columns_service`, the gate (updates only), the errors, `Undo` and `Redo`, the CLI commands, `test_reader.py` entries, `docs/undo.md`. |
| 140 | Migration b; `SoftDeletable`; the live-only listener; the partial indexes; `soft_delete_row_service`, `restore_row_service`, `crud_restore`, `owned_rows` in the revert; (d); the gate gains the six tables; the read guard for them; docs. |
| 141 | (b) in both directions; `live_referrers_service`, `undone_targets_service`, `writers_of_service`; the gate gains `accounts`, `units`, `split_groups`, `rules`; the read guard for them; docs. |
| 142 | Migration c; lines reverted with their entry; (c) and `LotShortfall.entry_id`; the gate gains `journal_entries`; the read guard for entries and lines; docs. |
| 143 | The gate gains `classifications`; the import, undo and re-import tests with the fixture statements; the mirror and fall-through restoration tests; the import refusal tests; docs. |
| 144 | The gate gains `splits`, then **the gate is deleted**; the read guard for classifications and splits; undo of every correction and of `classify-rules`; tests that the corrections are unchanged; docs. |
| 145 | The oracle comparison; undo then redo compared row by row for every write command in the oracle script; crash tests; the guards' completeness assertions; the `dev/docs/migrations.md` rule; the README roadmap. |

### 15.3 Order

**Unchanged, 137 → 145.** The dependencies hold:

- 138 needs 137's columns;
- 139 needs both;
- 140's soft-delete revert needs 139's engine;
- each later slice needs the previous one's refusals.

No issue needs splitting.

A review stop after 138 fits the spec: slice 1 stands alone, with a complete,
readable trail. Others fit after 141 (everything without journal entries) and
after 145.

### 15.4 Changes to the issues' acceptance criteria

1. **137.** The no-regression oracle is captured first. The two existing
   oracle comparisons stop comparing `list-operations` blocks (§16.2).
2. **138.** "A migration adds the after-value column" is met by 137's
   migration a (§11).
3. **139.** Refusal (a) is the refined rule of §7.1 (§16.3).
4. **140.** Gains the live-only listener for every soft-deletable table (§5.2),
   the partial indexes for accounts, units and split groups, and refusal (d)
   (§16.5).
5. **141.** `remove-rule` does not exist; retirement is covered through
   `apply-rules` and `edit-rules` (§16.1). Gains (b)'s second direction
   (§16.4). "Reads of accounts, units and split groups return live rows
   only" is delivered by 140's mechanism; 141 adds the guard.
6. **142–144.** "… filtered to live rows in every read" is likewise
   delivered by 140; each slice extends the read guard. The
   `journal_entries.reference` partial index named by 143 lands with 142's
   migration c.
7. **145.** "Every existing test passes unchanged" excludes the tests listed
   in §16.2.

---

## 16. Gaps in the spec and the issues, and how they were settled

The user answered on 2026-11-29. Each item is marked **Resolved** (settled
as this design proposed), **Decided by the user**, **Open**, or **Note** (a
consequence recorded so it is not rediscovered). The coordinator is applying
the issue changes of §15.4, `AGENTS.md` and the roadmap; this design does not
edit them.

1. **Resolved: `remove-rule` no longer exists.** Issue 141 named it, but
   `retire-quick-rule-commands` removed it. A rule is retired by deleting it
   from the file and running `apply-rules` or `edit-rules`, and undoing that
   group restores it. The criterion reads "rule creation or retirement
   through `apply-rules` and `edit-rules`".
2. **Resolved: issue 145 reads "every existing test passes, except those that
   pin `list-operations` output or the per-call shape of update
   operations".** The spec itself changes `list-operations` output and
   records one operation per changed column. These change:
   - `test_cli.py`'s three `list-operations` tests (header and rows);
   - `test_init.py::test_the_state_write_is_audited`, which parses
     `list-operations` rows;
   - `test_settings.py`, which reads `list-operations`;
   - `test_operation_services.py`, if `list_operations_service`'s return
     changes;
   - `test_classify_rules.py::test_one_operation_group_holds_every_write`:
     it expects one `update` per classification, but each moved
     classification now records one per changed column (`final_account_id`,
     `rerun_rule_id`, and `kind` when it changes);
   - the `list-operations` blocks of `fixtures/pre_feature_baseline.txt` and
     `fixtures/transfer_baseline.txt`, which the comparisons skip rather than
     recapture (those scripts say "do not edit without recapturing from
     pre-feature code");
   - the two `list-operations` examples in `recording-entries.md` and
     `reports.md`.

   Found while building 137, and allowed on the same grounds:
   - `test_accounts.py::test_add_account_success`: `ListOperations` returns
     groups rather than `Operation` rows;
   - `test_transfer_migrations.py::test_head_is_pinned`: removed, the head
     pin lives in `test_undo_migrations.py`;
   - `test_price_guards.py`: pins the clock, because it compares two
     `list-operations` outputs that now carry a time.

   The spec's own no-regression goal, every command except
   `list-operations`, holds.
3. **Resolved: refusal (a) excludes a live undo of a later group (§7.1).**
   Read literally, "a later live group touched an entity that this group
   touched" counts such an undo as a blocker. Take G, G2 changing the same
   cap, then undo G2: undoing G would be blocked by that undo, and undoing
   the undo reinstates G2, which blocks again. The exclusion still catches
   the case the rule exists for (case 4 in §7.1's table).
4. **Resolved: refusal (b) runs in both directions (§7.2).** Rows a revert
   restores or re-points must not reference a row whose creation was undone.
   For example: add account X; add a rule on X; retire the rule; undo
   `add-account X` (allowed, since the retired rule is not live); then undo
   the retirement. That last undo is refused, naming the undo of X. Retired
   rules stay valid targets, as today.
5. **Resolved: refusal (d) for a unique-key clash (§7.4).** Undo
   `add-account X`, add X again, redo the first group: refused, naming the
   group that created the live X, instead of failing with a raw
   `UNIQUE constraint failed` message.
6. **Decided by the user: lazy creation stays.** The first `record` creates
   EUR, the first import creates both unclassified buckets, and the first
   remittance creates `Pending Remittances`.
   - Under (b), that group cannot be undone while any later live group posts
     to those rows, even an unrelated import into another account.
   - Once it is undone, a later group that used them cannot be redone,
     because they are undone creations. Re-running the command recreates
     them.

   Creating them at `init` instead would change `list-accounts` and
   `list-units` output on every new ledger. `docs/undo.md` explains the
   consequence (§12).
7. **Note: pre-feature groups are recognised by `undoable = false`, not by a
   missing label,** because `init` is labelled and must be refused (§2.3).
   The migration marks every existing group not undoable, including groups of
   only creates, which could technically be reverted. That is the spec's
   rule.
8. **Decided by the user: labels put command names into use cases.** TR §10 kept use cases
   name-free, and the spec overrides that. Two consequences:
   - `cli-command-naming` must update label strings, and old labels remain as
     history;
   - `apply-rules` and `edit-rules` share `ApplyRuleFile`, so both label
     their groups `apply-rules (…)`. Distinguishing them would mean passing
     the command name into the use case.

   The user chose on 2026-11-29 to keep the shared `apply-rules (…)` label
   for both.
9. **Decided by the user: time-machine is approved as a dev dependency.**
   `list-operations` prints a time, so the checked docs examples pin the
   clock and the timezone (§12).
10. **Resolved: an update that changes nothing records nothing.** Today such
    a call records an `update`. "One operation per changed column" means zero
    for zero. Only `list-operations` can show the difference.
11. **Note: (c) on a ledger whose replay already fails** refuses every entry
    revert with that failure, naming the group of the failing entry. Undoing
    that group is allowed. This inherits TR §17.3.
12. **Note: "marks the groups that cannot be undone"** is read as
    pre-feature and `init` groups. Marking groups that are currently blocked
    would run (b) and (c) for every group on every listing.
13. **Note: dependencies without a shared row are not detected.** Prices
    fetched after `set-price-source` stay when the binding's creation is
    undone, because prices reference the unit, not the binding. The spec's
    "reads as if the group had never run" holds for the undone group's own
    rows; the later group's closes remain as valid facts. No other
    write-dependency without an FK was found.
14. **Note: `set-setting`'s undo has no checked docs example.** The
    `SETTINGS` registry is empty, so the command cannot succeed on a real
    ledger. The undo is tested with a key registered by the test, as
    `test_settings.py` already does.
15. **Note: the time of a soft delete is not preserved across undo and
    redo.** A retired rule redone gets a new `deleted_at`. Nothing reads it,
    and live rows are exact.
16. **`AGENTS.md`** gains a paragraph once this lands; the coordinator is
    applying it. Proposed:

    > Every runtime write goes through the `crud_*` decorators, which record
    > one `Operation` per created, deleted or restored row and per changed
    > column (before-value in `state`, after-value in `after_state`). Undo
    > reverts one `OperationGroup` atomically and is itself a group, linked
    > by `undoes_group_id`. Nothing is physically deleted: rows carry
    > `deleted_at`, every read inside `ctx.run` sees live rows only, and
    > every unique key is a partial index over live rows.

17. **The roadmap** still listed `undo-delete-edit` under early 2027; the
    coordinator is updating it.

---

## 17. Testing notes

The layers are the existing ones: pure tests, use cases against `session` /
`session_factory`, the CLI through `CliRunner`, docs examples, guards and
migrations. All data is fictional.

### 17.1 Pure

- **`trail_state`:**
  - a chain of writes;
  - undo; undo then redo; undo, redo, undo (two undos of one group, one live);
  - an explicit undo of a redo (level 3).
- **Target selection:**
  - bare `undo` skips undos and redos but never skips a refused write;
  - bare `redo` picks the newest odd level;
  - `undo` of a non-live group is refused.
- **The (a) predicate:** every row of §7.1's table.
- **`encode_value` and `decode_value`** (`tests/test_model_serde.py`):
  - every metadata column round-trips;
  - `""` versus NULL;
  - a `date` decodes;
  - `Decimal("200.00000000")` keeps its scale;
  - `datetime` is not mistaken for `date`, nor `bool` for `int`;
  - `FlattenedDeserializer` and `PlainDeserializer` keep `""` and decode a
    `date`, since both now call `decode_value`.

### 17.2 The trail

- Capture:
  - one op per changed column;
  - a column set twice in one call is merged;
  - a column set and set back gives none;
  - no group when nothing changed.
- The label and link land on the group at commit. A use case that writes
  nothing leaves no group.
- `init`'s group is `init` and not undoable. Migrating a pre-feature ledger
  marks every group not undoable.
- `list-operations`:
  - group, time, label, undo status, and changes;
  - a pre-feature update shows no values.

### 17.3 Undo and redo

- **Spec testables:**
  - set-cap 200 → 250, undo, redo;
  - record 50.00 and undo: `balance`, `net-worth`, `net-worth-history` and
    `entries-in-period` as before;
  - import into the wrong account, undo, re-import;
  - buy 10, sell 10, undo the buy is refused naming the sale's group;
  - add X, record to X, undo X is refused naming the record's group.
- **One test per command** in issues 140, 141, 143 and 144, asserting reports
  read as if it never ran.
- **Redoing from scratch:**
  - re-import;
  - the same account name;
  - the same close;
  - the same state date;
  - a second `uncomplete-remittance` after undoing the first;
  - re-splitting after undoing `split-line`;
  - re-absorbing a mirror after undoing the Savings import.
- **Restoration:** an absorbed mirror and a cancelled fall-through return to
  their earlier state (143).
- **Each refusal** ((a), both directions of (b), (c) and (d), plus
  `GroupNotUndoable`, `GroupAlreadyUndone`, `NothingToUndo`, `NothingToRedo`,
  and `NotUndoableYet` until 144) asserts:
  - a snapshot of every table is unchanged;
  - the group count is unchanged;
  - the message names the blocker.
- **Reader devices** refuse `undo` and `redo` (`test_reader.py`).

### 17.4 Guarantees (145)

- **No regression:** `undo_baseline.txt` is byte-identical. The two existing
  oracles pass, minus `list-operations`.
- **Exactness:** for every write command in the oracle script, run it, undo
  it, redo it, and compare every live row of every non-trail table, row by
  row, with the state right after the command.
- **Crash:** monkeypatch `soft_delete_row_service` (then
  `set_columns_service`) to fail on its second call. The ledger and the group
  count are unchanged.
- **Completeness:**
  - the read guard's scope equals every `SoftDeletable` mapper, and its
    command list equals every read command;
  - the write guard ran on every write command in `_WRITE_ARGV`.

### 17.5 Migrations

For each of a, b and c:

- a round trip when empty;
- b and c refuse a downgrade with one soft-deleted row, leaving the schema
  untouched;
- a partial index lets a soft-deleted and a live row share a key and refuses
  two live ones;
- the duplicate error messages are unchanged;
- `HEAD_REVISION` is pinned.

---

## 18. Found while building

Recorded as the slices land, so they are not rediscovered.

### 18.1 Slice 140

- **Undoing a creation can leave a dependent row behind.** Undoing `set-cap`
  while a later `end-cap` exists leaves a lone "no cap" entry, which
  `end-cap` itself refuses to create. Reports do not break. Neither (a) nor
  (b) sees it: no row or foreign key is shared. §16.13's "no other
  dependency found" is wrong here. Accepted for now.
- **`redo` after a newer `set-sampling-rules` succeeds and changes nothing**:
  the newest live row wins, so the redone older list stays hidden. Neither
  (a) nor (d) fires.
- **After a refused redo and undoing the blocker, a bare `redo` brings back
  the blocker.** Inherent in §6.2; the docs say to name the group.
- `writers_of_service` landed in 140 (creates only); 141 adds `fields`.
- `RowRef` lives in `kohle/domain/row_ref.py`.

### 18.2 Slice 141

- **Direction 1 of (b) runs only on an undo, not a redo.** A redo of a rule
  retirement also soft-deletes the rule, and retiring a rule is allowed while
  classifications name it, so applying (b) there would refuse a valid redo. A
  soft delete at odd level is an undone creation; at even level it is a
  retirement redone.
- **Service shapes differ from §6.4.** `undone_targets_service` returns
  `dict[RowRef, int]` (the int is the undoing group, needed to name it as a
  blocker); `live_referrers_service` returns `list[Referrer]` (row and
  column, because `writers_of_service(fields)` needs the column);
  `referenced_rows_service` is new, for direction 2.
- A row with two foreign keys pointing at removed rows is named through one
  column only. Owned rows (lines) are not checked as referenced rows, since
  nothing points at them.
- `rules` is excluded from the "guard notices an unfiltered read" test: every
  rule read filters retired rules itself. The twin test covers it.

### 18.3 Slice 142

- Migration c covers the unique keys of `journal_entries`, `journal_lines`,
  `classifications` and `splits`, per §11, not only `journal_entries.reference`.
- (b) runs before (c). The first entry creates EUR lazily, so undoing it hits
  (b) first and names the same sale group with reason "still used" rather
  than "lots" (§16.6). The docs examples open with a deposit for this reason.
- (c) replays only when the revert soft-deleted or restored a
  `journal_entries` row; `replay_ledger` needs the People root, which every
  migrated ledger has.
- `LotShortfall` gained `entry_id`; `UndoBlocked` gained an optional
  `detail`; `BlockReason.lots` is new.

### 18.4 Slice 143

- No migration and one production line: `classifications` joins the gate.
  The generic revert already handles import, undo, re-import, and the absorb
  and cancel cases.
- The gate (§6.5) names only `splits` after 143, so `reclassify`,
  `join-transfer`, `complete-remittance` and `classify-rules` groups are
  already undoable. 143 tests them only as blockers of an import; 144 owns
  undoing them.
- A refusal naming a `split-line` group advises "Undo N first", which is
  unactionable until 144.

### 18.5 Slice 144

- The slice gate (§6.5) and `NotUndoableYet` are deleted; §17.3's mention of
  the refusal no longer applies.
- **A revert that writes nothing records an empty group** (`ctx.ensure_group()`),
  an extension of §2.4's "a use case that writes nothing leaves no group". A
  refusal would stall every bare `undo` behind that group, since undo never
  skips. No command reaches it today: every correction posts an entry beside
  its updates.
- A group with an update whose `field` is NULL (written between 137 and 138)
  is refused as not undoable.

### 18.6 After 145: the codec moved

- `encode_value` and `decode_value` live in
  `kohle/infrastructure/value_codec.py`, not `model_serde.py` as §3.4 says.
  §15.1 rejected a separate codec module because it would have left a second,
  faulty converter beside it; that converter is gone.
- Bool decoding is strict: `true`/`1` and `false`/`0`, anything else raises.
  A lenient decode would have written `False` back into a row on undo.
