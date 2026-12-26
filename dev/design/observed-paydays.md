# Design: Observed paydays (the salary credit sets the payday)

Spec: `dev/specs/observed-paydays.md` (frozen). Issues: `dev/issues/188`–`191`.

Precedents, cited by short name:

- **RS**: `dev/design/recurrence-sweep.md` (§6 migrations, §7 the payday
  functions, §8 `payday` caps, §9 missing histories, §10 the salary sample,
  §11 errors)
- **UD**: `dev/design/undo-delete-edit.md` (labels §4, live rows §5, the
  generic revert §6, refusals (b) and (d) §7)
- **BG**: `dev/design/budgeting.md` (`cap_periods`, `check_cappable`, the
  refusal gate)
- **EC**: `dev/design/expense-classification.md` (a correction is a reversing
  pair, never an edit)

Layering stays `app -> use_cases -> services -> infrastructure/domain`. Only
services touch a `Session`. Functions return `Result[T, E]`.

**Upstream state this design assumes.**

- The spec is in `dev/specs/`, so it is frozen. It and issues 188–191 are
  untracked in git.
- Branch `payday-corner-cases` holds the implemented recurrence sweep
  (b08c71b..ea75d36, including the `2nd last <weekday>` kind). The migration
  head is `d2f8b6a4c391`.
- **The spec's three open questions are settled by the user, as their
  defaults.** The spec is not edited, so they are recorded here:
  1. **The first credit, like the last, stands for its nearest rule date**
     (§3.3), so a late first salary (rule date 30 December, credit 2
     January) does not leave both dates as paydays.
  2. **The overdue marker shows from the forecast day itself**, before that
     day's statement is imported (§6.3).
  3. **`payday dates` defaults to `--to` today and `--from` 1 January of
     `--to`'s year**, as `report budget` does (§5.4).
- Decisions that go beyond the spec are collected in §11, and gaps in the
  spec and the issues in §12.

---

## 1. Summary of the shape

| Concern | Decision | § |
|---|---|---|
| What a credit is | A date on which the live lines of the salary account's subtree net to a credit (credit quantity minus debit quantity, per unit, above zero). A reclassification is a reversing pair dated the original entry's date, so it removes the credit; a debit never makes a payday. | 2.1 |
| Where credits are read | No new service: `descendant_account_ids_service` + `account_lines_service`, once per distinct salary account, only when some payday entry has an account. The netting is the pure `credit_dates` in `payday.py`. | 2.2 |
| The derivation's input | `PaydayChange` gains `account_id` and `credits` (that entry's credit dates inside its span). Filled by the loader `observed_payday_history(ctx)`; the pure functions read only `credits`. | 3.1 |
| An entry's span | `[D_i, D_{i+1} − 1]`, the last open-ended: the same for every entry whatever its account. An account observes only inside its own entry's span. | 3.2 |
| Stands for | The entry's own rule date nearest the credit, by calendar days, looked for on both sides with no span limit; a tie takes the earlier rule date. | 3.3 |
| Paydays and forecasts | Per span with credits: rule dates before the first credit's stood-for date are `rule` paydays, every credit is `observed`, rule dates after the last credit's stood-for date are `forecast`s (not paydays). A span with no credit: every rule date is a `rule` payday. | 3.4 |
| Pure API | `paydays` (observed + rule in a range), `next_expected` (next payday or forecast), `previous_payday`, `payday_boundary` (the period end for caps, with the overdue state), `credit_dates`, `observe`. `recurrence.py` gains `previous_occurrence`. | 3.5 |
| Storage | One migration after `d2f8b6a4c391`: nullable `payday_entries.account_id`, FK `fk_payday_entry_account` to `accounts`; the partial unique index is dropped and recreated around the batch rebuild. | 4 |
| The FK and undo | Nothing new: the generic refusals (b) of UD §7.2 already walk every FK. Undoing `account add Salary` is refused while a live payday entry names it; redoing a payday write whose account's creation was undone is refused. No archive command exists. | 4.2 |
| `payday set --account` | Exists, is income, is not `Unclassified Income`; parent allowed. Refusal lists the accounts that can. Omitted clears it. Label `payday set start last workday --account Salary`. | 5.1 |
| `payday list` | A fourth column `account`, `-` when none. | 5.3 |
| `payday dates` | `date`, `source`, `stands for`; range as `report budget`; a range ending today ends with the next expected date as `forecast`. | 5.4 |
| `payday` caps | `cap_periods(…, through, *, today)`; the payday boundary is the next payday, or the forecast while none has come, or today once the forecast has passed (`Period.overdue_since`). A passed forecast never cuts a period. | 6 |
| Overdue marker | `salary overdue since 2027-01-29`, appended by the CLI to the `note` of each `payday` cap's running row. Not in the shared `budget_note`, so the TUI shows none. | 6.3 |
| Salary sample | `NetWorthHistory` takes the loader's history; `sample_dates` samples observed and rule paydays, never forecasts. Rule-only ledgers are byte-identical. | 7 |
| Import line | The CLI reads the observed payday dates before and after the import; each newly observed date prints `Payday D (Account): period A – B closed`. No account, no new date, a re-import, or a refused derivation: nothing extra. The TUI is untouched. | 8 |

New and changed files:

| File | Change | Slice |
|---|---|---|
| `kohle/domain/models.py` | `PaydayEntry.account_id`, `.account` | 188 |
| `kohle/db/migrations/versions/<rev>_payday_account.py`, `kohle/db/schema.py` | §4 | 188 |
| `kohle/domain/domain_errors.py` | §9 | 188 |
| `kohle/services/payday_services.py` | `account_id` through list/create/update/put | 188 |
| `kohle/use_cases/recurrence.py` | `previous_occurrence`, `_longest_gap` | 188 |
| `kohle/use_cases/payday.py` | §3, §5; `payday_boundary` 189; `ObservedPaydays`, `ClosedPeriods` 191 | 188, 189, 191 |
| `kohle/use_cases/sampling.py` | `.on` of the derived paydays (no behaviour change) | 188 |
| `kohle/use_cases/budgeting.py` | §6 | 189 |
| `kohle/use_cases/reporting.py` | §7 | 190 |
| `kohle/app/cli/cli.py` | `payday set --account`, `payday list`, `payday dates` (188); the marker (189); the import line (191) | 188, 189, 191 |

---

## 2. Decision 1: what a salary credit is, and how it is read

### 2.1 Netting per date, not raw credit lines

The spec says "every credit to that account (or its subtree) is an observed
payday … Debits to the account are ignored", and pins: "a credit to `Salary`
on 15 January cuts a period. Once it is reclassified to `Bonus`, the period
runs on."

**Reclassification never edits a line.** `post_correction` (EC §7.1, used by
`ledger-entries reclassify` and `classification-rules run`) posts a reversing
pair *dated the original entry's date*: a debit on the old final account and
a credit on the new one. So after `reclassify 15-Jan → Bonus` the original
credit to `Salary` on 15 January is still a live line, beside a debit to
`Salary` on the same date. Counting raw credit lines while ignoring debits
would keep 15 January as a payday and fail the spec's own testable.

**The definition this design uses:**

> A date `d` is a credit date of account `A` when, over the live journal
> lines on `A` and its subtree with `entry_date = d`, the sum of the credit
> quantities minus the sum of the debit quantities is above zero for some
> unit.

```python
# payday.py, pure
def credit_dates(lines: Iterable[JournalLine]) -> list[date]:
    """Ascending dates on which `lines` net to a credit in some unit. A
    correction is a reversing pair dated the original entry's date, so a line
    reclassified away nets to nothing on its date."""
```

- **Per (date, unit), by `quantity`.** `post_correction` copies `quantity`
  and `unit_id` exactly (not `cost`), so a reversing pair cancels exactly in
  quantity. `value` would not: a line with a stated `cost` would leave a
  rounding residue.
- **The double-entry sign.** An imported cash row with a positive amount
  debits the cash account and credits the counterpart (`journal.py`,
  `is_debit=amount < 0` on the counterpart line). A salary arriving is
  therefore a line with `is_debit = False` on the income account. Quantities
  are stored as magnitudes.
- **The spec's cases hold:**

  | Ledger lines on the `Salary` subtree, all dated 15 Jan | Net | Payday on 15 Jan? |
  |---|---|---|
  | import, rule → `Salary`: Cr Salary 2600 | +2600 | yes |
  | then `reclassify → Bonus`: + Dr Salary 2600 (Cr Bonus) | 0 | no |
  | import → `Unclassified Income` (not in the subtree) | none | no |
  | then `reclassify → Salary`: + Cr Salary 2600 (Dr Unclassified Income) | +2600 | yes |
  | `reclassify Salary → Base` (a child of `Salary`): Cr Salary, Dr Salary, Cr Base | +2600 | yes, once |
  | two credits the same day | +a+b | yes, one payday |
  | a debit alone (a clawback on 5 Feb) | −x | no |
  | undo of the import, or of the reclassify | lines not live | as before that write |

- **"Debits are ignored" is kept in the sense that matters**: a debit never
  makes a payday. It differs from a literal reading in one case only: a debit
  on the same date as a credit offsets it, and a full same-day clawback
  cancels that payday. That is the price of honouring the reclassification
  testable, and it is flagged in §11.

### 2.2 The read

- **No new service.** Per distinct `account_id` among the live payday entries:
  `descendant_account_ids_service(ctx, account_id)` (the account and its
  subtree) and `account_lines_service(ctx, ids)` (lines with their entry,
  ordered by date). Both already serve `report budget`.
- **Live rows only, by construction.** Both are ORM selects inside `ctx.run`,
  so UD §5.2's loader criteria apply to lines and entries. An undone import
  soft-deletes its entries and their owned lines; a soft-deleted entry's lines
  are never read. No explicit filter is added.
- **Read only when needed.** A history whose entries have no account reads no
  line, so rule-only ledgers do exactly the queries they do today.
- **All dates, no range filter.** Whether a rule date inside a report's range
  is a payday depends on the first and last credit of its span, which may lie
  outside the range.
- **Cost on a large ledger.** `journal_lines.account_id` has no index (the
  live unique index leads with `entry_id`), so each read is one scan of
  `journal_lines` joined to `journal_entries`, returning a few dozen rows a
  year. On 100 000 lines that is in the tens of milliseconds, one more scan
  of the kind `report budget` already makes for every capped account and
  `net-worth-history` already makes for all lines. No index is added (§10,
  alternative 11).
- **Where:** the loader `observed_payday_history(ctx)` in `payday.py`
  composes these services with the pure functions, as `current_sampling_rules`
  and `budget_accounts` do. The derivation itself never sees a `Session`.

---

## 3. Decision 2: the derivation (`kohle/use_cases/payday.py`)

### 3.1 Inputs and outputs

```python
@dataclass(frozen=True, slots=True)
class PaydayChange:
    effective_from: date
    rule: Recurrence
    account_id: int | None = None
    # The entry's credit dates inside its own span, ascending. Empty for an
    # entry without an account, or with one that saw no credit there.
    credits: tuple[date, ...] = ()

class PaydaySource(Enum):
    observed = "observed"
    rule = "rule"
    forecast = "forecast"

@dataclass(frozen=True, slots=True)
class Payday:
    on: date
    source: PaydaySource
    stands_for: date            # a rule payday or a forecast stands for itself

def payday_history(entries) -> Result[list[PaydayChange], NoStartPayday | InvalidRecurrence]
    # unchanged, and now copies account_id; credits stay ()
def observe(history: Sequence[PaydayChange], credits: Mapping[int, Sequence[date]]) -> list[PaydayChange]
    # each change with an account gets the dates of credits[account_id] inside its span
def observed_payday_history(ctx) -> Result[list[PaydayChange], PaydayReadError]
    # list entries → payday_history → credit_dates per distinct account → observe
```

- **The pure functions read `credits` only**, never `account_id`. An entry
  with an account and no credit in its span is indistinguishable from one
  without an account, which is exactly the spec's "behaves as today".
- **`payday_history` alone gives an unobserved history.** Callers that want
  observed paydays call the loader. After slice 190 only the loader and the
  tests call `payday_history` (§13, risk 4).

### 3.2 An entry's span

Entries are the live `payday_entries`, oldest first; `D_0 = START`.

- Span `S_i = [D_i, D_{i+1} − 1]`; the last is `[D_n, ∞)`. The span depends
  only on the from-dates, never on accounts.
- **A credit belongs to the span its `entry_date` falls in,** and counts only
  if that span's entry has an account whose subtree took it.
  - A credit before an entry's from-date is not that entry's. It belongs to
    the previous span, and counts there only if the previous entry has an
    account that took it.
  - A credit dated after the next entry starts is the next entry's, under
    the next entry's account.
- **A later entry with an account and an earlier one without:** the earlier
  entry stays rule-only for its whole span, even if the later entry's account
  received credits during it. The account starts observing on its own entry's
  from-date.
- **An earlier entry with an account and a later one without:** observation
  stops on the day before the later from-date; the later span is rule-only.
- The only thing that reaches outside a span is a credit's *stood-for date*
  (§3.3), which is a label and a threshold inside the span, never a payday of
  another span.

### 3.3 Stands for

```python
def _stands_for(rule: Recurrence, day: date, calendar_on) -> date:
    before = previous_occurrence(rule, day + timedelta(days=1), calendar_on)  # ≤ day
    after = next_occurrence(rule, day - timedelta(days=1), calendar_on)       # ≥ day
    return before if day - before <= after - day else after
```

- **Nearest by calendar days, on the entry's own rule, under the calendar in
  force on the unshifted date** (as every rule date is computed).
- **Not limited to the span.** A credit on 4 January under an entry from
  1 January stands for 30 December, its honest meaning (December's salary,
  late), and the forecast after it is 29 January. Limited to the span, it
  would stand for 29 January and push the forecast to 26 February (§10,
  alternative 7).
- **A tie takes the earlier rule date.** A tie needs an even gap and a credit
  exactly in the middle (`day 1`, credit 15 February 2027: 14 days either
  side). The earlier date means that a first credit leaves no fallback payday
  half a period before it, and a last credit forecasts half a period ahead
  rather than one and a half, so an overdue salary shows sooner (§10,
  alternative 8).
- **Monotone:** for credits `c1 < c2`, `_stands_for(c1) ≤ _stands_for(c2)`,
  ties included.

### 3.4 The rule, per span

For span `S` with rule `R` and credits `C` (ascending):

- **`C` empty:** every date `R` lands on in `S` is a `rule` payday, standing
  for itself. This is today's `paydays()`.
- **`C` not empty,** with `a = _stands_for(C[0])` and `b = _stands_for(C[-1])`:
  - each `R` date in `S` before `a` is a `rule` payday (the fallback);
  - each credit is an `observed` payday standing for `_stands_for(c)`;
  - each `R` date in `S` after `b` is a `forecast`, not a payday;
  - `R` dates in `[a, b]` are neither: a month with no credit between two
    credits is not filled in.

**Order inside a span (proved by nearness):** every fallback date is before
`C[0]`, and every forecast is after `C[-1]`. A rule date strictly between a
credit and its stood-for date would be nearer to the credit, so none exists;
and a rule date equal to a credit is its own stood-for date. So no rule
payday ever coincides with a credit, and spans are tiled in date order.

**Forecasts belong to their span.** In the last span they run without end;
in an earlier span they stop at the span's end. A forecast is never a payday,
passed or not; it matters only as the expected end of a running period (§6).

### 3.5 The pure functions

```python
def paydays(history, calendar_on, start: date, end: date) -> list[Payday]
    """The observed and rule paydays in [start, end], ascending. No forecasts."""
def next_expected(history, after: date, calendar_on) -> Payday
    """The first payday or forecast strictly after `after`. Total: the last
    span yields a rule payday or a forecast without end."""
def previous_payday(history, before: date, calendar_on) -> Payday
    """The last observed or rule payday strictly before `before`. Total for any
    real date: the `start` span has rule dates back to year 1."""
def payday_boundary(history, after: date, today: date, calendar_on) -> Boundary   # 189, §6.1
```

Algorithms (per-span quantities `a`, `b` are computed on use, two
`_stands_for` calls per span with credits):

- **`paydays`:** for each span, clamp to `[max(start, D_i), min(end, E_i)]`;
  rule-only: `occurrences(R, lo, hi)`; with credits: `occurrences(R, lo,
  min(hi, a − 1))` as `rule`, then the credits in `[lo, hi]` as `observed`.
  The `start` span is clamped by `start` so nothing walks from year 1 (RS
  §16 risk 7).
- **`next_expected(after)`:** from the span holding `after + 1`, in span
  order. Rule-only: `next_occurrence(R, floor)` where `floor = after` for
  `START` and `max(after, D_i − 1)` otherwise, kept if inside the span. With
  credits, the first that exists of: that rule date if it is before `a`
  (`rule`); the first credit after `after` (`observed`); the first `R` date
  after `max(after, b, D_i − 1)` inside the span (`forecast`). Otherwise the
  next span.
- **`previous_payday(before)`:** from the span holding `before − 1`,
  backwards. Rule-only: `previous_occurrence(R, min(before, E_i + 1))` if it
  is on or after `D_i`. With credits: the last credit before `before`, else
  `previous_occurrence(R, min(before, a, E_i + 1))` if on or after `D_i`
  (`rule`). Otherwise the previous span. Forecasts are skipped.
- **`previous_occurrence`** (new in `recurrence.py`, beside
  `next_occurrence`): "the last date the rule lands on strictly before
  `before`" = the last of `occurrences(rule, before − _longest_gap(rule),
  before − 1)`. `_longest_gap` bounds the distance between consecutive dates:
  62 days for the month-based kinds (35 unshifted plus any shift), `n` /
  `7n` / `31n` for `every n days|weeks|months`, 366 for `yearly`. Pure,
  calendar asked only for shifting kinds, like the rest of the module.

### 3.6 Worked cases

Entry `start`, `last workday`, calendar `DE-BY`, account `Salary`, unless
stated. Rule dates (computed with the bundled plugin): 2026-09-30, 10-30,
11-30, 12-30 (31 December is closed), 2027-01-29, 02-26, 03-31.

| # | Case | Credit dates | Stands for | Paydays (source) | Not paydays |
|---|---|---|---|---|---|
| 1 | No account | — | — | every rule date (rule) | — |
| 2 | Account, no credit in span | — | — | every rule date (rule) | — |
| 3 | Spec example | 11-27, 12-22 | 11-30 (3 vs 27 days); 12-30 (8 vs 22) | …, 09-30, 10-30 (rule); 11-27, 12-22 (observed) | 11-30, 12-30; forecasts 01-29, 02-26, … |
| 4 | Late first salary (open question 1) | 2027-01-04 | 12-30 (5 vs 25) | …, 11-30 (rule); 01-04 (observed) | 12-30; forecast 01-29 |
| 5 | Missing month | 11-27, 2027-01-28 | 11-30; 01-29 | …, 10-30 (rule); 11-27, 01-28 | 11-30, 12-30 (not filled: one period 11-27 – 01-27); forecast 02-26 |
| 6 | Two credits near one rule date (salary, a bonus left in `Salary`) | 12-22, 12-28 | both 12-30 | 12-22, 12-28 (observed) | forecast 01-29; `payday dates` shows both standing for 12-30 |
| 7 | Two credits the same day | 12-22 (net of both) | 12-30 | 12-22 once | — |
| 8 | Reclassified away | 01-15 nets to 0 | — | as if no credit | 01-15 |
| 9 | Mid-month bonus left in `Salary` | 12-22, 01-15 | 12-30; 01-29 (14 vs 16) | 12-22, 01-15 | forecast 02-26 (pushed a month; visible in `payday dates`) |
| 10 | Tie, rule `day 1` | 2027-02-15 | 02-01 (14 = 14, earlier) | …, 01-01 (rule); 02-15 | 02-01; forecast 03-01 |
| 11 | Later entry has the account: `start` rule-only, `2027-01-01` same rule with `Salary` | 12-22 (ignored: `start` span has no account), 01-28 | 01-29 | 12-30 (rule, `start`); 01-28 (observed) | forecast 02-26 |
| 12 | Earlier entry has the account: `start` with `Salary`, `2027-03-01` `last thu` without | 12-22, 01-28, 02-26 in `start`; 03-30 ignored (next span has no account) | b = 02-26 | 12-22, 01-28, 02-26; 03-25 (rule, `last thu`) | no forecast in `start` (span ends 02-28) |
| 13 | Late credit across an entry boundary: `start` rule-only, `2027-01-01` with `Salary` | 01-04 | 12-30 (outside its span) | 12-30 (rule, `start`); 01-04 (observed) | entries are independent: two paydays five days apart (§10, alternative 9) |
| 14 | Future-dated next entry: `start` with `Salary` (last credit 12-22), `2027-02-01` `last thu` without; today 2027-01-10 | 12-22 | 12-30 | 12-22; 02-25 (rule, new entry) | forecast 01-29 (inside `start`'s span, which ends 01-31): the running period ends 01-28, and from 01-29 it is overdue until 02-25 ends it |

### 3.7 The loader's errors

`observed_payday_history` returns `NoStartPayday` and `InvalidRecurrence`
from `payday_history` before reading any line, then `AccountError` and
`JournalError` from the services. `PaydayReadError = PaydayError |
InvalidRecurrence | AccountError | JournalError`. `NetWorthHistory` keeps
turning `NoStartPayday` into `payday_missing` (RS §9).

---

## 4. Decision 3: storage

### 4.1 The migration (`<rev>_payday_account.py`, revises `d2f8b6a4c391`)

```python
class PaydayEntry(base, SoftDeletable):
    ...
    # The income account whose credits are this entry's observed paydays;
    # NULL: the rule alone.
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", name="fk_payday_entry_account"), nullable=True)
    account: Mapped["Account | None"] = relationship("Account")
```

Upgrade:

1. Drop `uq_payday_entry_effective_from`.
2. `batch_alter_table("payday_entries")`: `add_column(account_id Integer
   NULL)`, `create_foreign_key("fk_payday_entry_account", "accounts",
   ["account_id"], ["id"])`. SQLite cannot add an FK with `ALTER`
   (`a1cebfe54f33`'s note), so batch mode rebuilds the table.
3. Recreate `uq_payday_entry_effective_from` with `sqlite_where deleted_at
   IS NULL`. Batch mode rebuilds from reflection and is not relied on to keep
   the `WHERE` (RS §6.1, §16 risk 6), so the index is dropped first and
   recreated after.

Every existing row gets `NULL`: existing entries stay rule-only until
`payday set --from start "<rule>" --account <name>`. Nothing is reset or
converted; no operation group is written (migrations never write one).

Downgrade refuses (`_refuse_if_unrepresentable`) when any `payday_entries`
row, live or soft-deleted, has `account_id` set, **or** any `operations` row
has `entity_type = 'payday_entries' AND field = 'account_id'`: an entry whose
account was set and later cleared has `NULL` now, but undoing that clear on
the old schema would write a column that does not exist. Otherwise it
reverses steps 3 to 1 (dropping the FK by its name, which is why the model
names it).

`HEAD_REVISION` moves; `test_migration_downgrade.py` gains
`BEFORE_PAYDAY_ACCOUNT = "d2f8b6a4c391"`.

### 4.2 What the FK does to undo, redo and archiving

**Nothing new is written for it.** The generic revert of UD §6–7 walks
`base.metadata`'s foreign keys, so the new FK is covered on first use:

| Write being reverted | Outcome | By |
|---|---|---|
| `payday set … --account Salary` (create) | soft-deletes the entry; nothing references `payday_entries` | §6.3 |
| a replace that set, changed or cleared the account | one `update` op on `account_id`, reverted in the row's single write | §6.3 |
| `account add Salary`, while a live payday entry names it | **refused**, naming the payday write (its create group, or the newest live group that updated `account_id`) | (b) direction 1, `writers_of_service` |
| redo of `payday set … --account Salary` after `Salary`'s creation was undone | **refused**, naming that undo | (b) direction 2 |
| undo of a replace that would restore `Salary` after its creation was undone | **refused**, naming that undo | (b) direction 2 |

- **Archiving.** kohle has no archive or delete command for accounts; an
  account stops being live only when its creation is undone, which the table
  above refuses while a live payday entry names it. So a live payday entry
  never points at a non-live account, and readers need no guard. A later
  archive command must treat `payday_entries` as a referrer; it will, if it
  uses `live_referrers_service` like undo does (§10, extension points).
- **Rename and move.** The FK holds the id, so a rename is followed with no
  change, and `payday list` shows the current name. A move changes the
  subtree, and the paydays follow on the next read.
- **Type.** No command changes an account's type, and `Unclassified Income`
  can be neither renamed onto (`ReservedAccountName`) nor moved
  (`KohleAccountFixed`), nor be a parent's child (it is created at the top
  level). The write-time check (§5.1) therefore holds for the life of the
  entry, and reads do not re-check it (§10, alternative 17).
- **No `ON DELETE` clause:** rows are never physically deleted.

---

## 5. Decision 4: the use cases and the CLI (slice 188)

### 5.1 `SetPayday`

```python
class SetPayday(UnitOfWork[PaydayEntry, PaydayWriteError]):
    def execute(self, effective_from: date, rule: str, employer: str | None,
                account: str | None) -> Result[PaydayEntry, PaydayWriteError]
```

- `account` is required positional, like `employer` (three call sites).
  `None` stores `NULL`: a replace without `--account` clears it, as the spec
  says.
- **Validation inside the transaction**, before the label is set:
  `list_accounts_service`, then the pure
  `check_salary_account(accounts, name) -> Result[Account, NotASalaryAccount]`,
  checked in this order so each message names the real problem
  (`check_cappable`'s reasoning):
  1. no live account of that name → `no such account`;
  2. `name == UNCLASSIFIED_INCOME` → `it holds income no rule has classified yet; classify the salary to an income account of its own` (it is an income account, so this comes before the type check);
  3. `type != income` → `it is an expense account` (asset, liability).
- A parent is accepted; its subtree counts.
- People accounts are not refused: the spec refuses only non-income and
  `Unclassified Income`, and a person is never an income account in practice.
- `put_payday_entry_service(ctx, effective_from, rule, employer, account_id)`:
  create; or update when any of the three columns differs (one `Operation`
  per changed column); or nothing when all three are equal, so a replay
  leaves no group.
- **Label:** `payday set <start|date> <canonical rule>[ --employer <name>][ --account <name>]`,
  each suffix only when given, in the spec's option order. Example:
  `payday set start last workday --account Salary`.

### 5.2 Errors (`kohle/domain/domain_errors.py`)

| Name | Base | Message | Slice |
|---|---|---|---|
| `NotASalaryAccount(name, problem, accepted)` | `PaydayError` | `'Groceries' cannot be the salary account: it is an expense account; income accounts that can: Bonus, Salary`; with none: `…; no income account can be yet, add one with `kohle-cli account add <name> --type income`` | 188 |

Unions:

- `PaydayWriteError = PaydayError | InvalidRecurrence | AccountError` (188)
- `PaydayReadError = PaydayError | InvalidRecurrence | AccountError | JournalError` (188)
- `PaydayDatesError = PaydayReadError | CalendarError` (188)
- `BudgetError` and `HistoryError` already contain every member.

### 5.3 CLI: `payday set` and `payday list`

| Command | Change | Output |
|---|---|---|
| `payday set` | `--account ACCOUNT`, help "The income account your salary is credited to; its credits set the paydays" | `Set payday from start: last workday, employer Acme GmbH, account Salary` (each part only when given; the account name as typed, which validation proved equal to the stored one) |
| `payday list` | fourth column `account`, `-` for none | `from  rule  employer  account` |

The `set` help's replace sentence becomes "…replaces it, employer and account
included." `list_payday_entries_service` adds `joinedload(PaydayEntry.account)`
(the unit of work closes the session before the CLI reads, as
`list_cap_entries_service` does).

### 5.4 `payday dates`

```python
class ListPaydayDates(UnitOfWork[list[Payday], PaydayDatesError]):
    def execute(self, start: date, end: date, today: date, *,
                calendars: Mapping[str, CalendarPlugin]) -> Result[list[Payday], PaydayDatesError]
```

- `observed_payday_history(ctx)`; then the calendar lookup, refused **only
  when some payday rule shifts** (BG §4.5's gate, as `QueryBudget` does), so
  a `day 25` payday needs no calendar.
- Rows: `paydays(history, calendar_on, start, end)`.
- **"A range that reaches today"** is `end == today` (`end` cannot be later,
  below). It then appends one row: `e = next_expected(history,
  previous_payday(history, today + 1).on)`. A forecast is appended as it is
  (it is overdue when `e.on ≤ today`); a rule date (a span with no credit) is
  appended with source `forecast`, since it has not come yet; a future-dated
  observed credit keeps its own source. The appended date is after every row,
  so order holds.
- **No `start` payday:** refuses with `NoStartPayday` (exit 1), the message
  naming `kohle-cli payday set --from start`.
- **CLI:** `payday dates [--from D] [--to D]`, `writes=False`, `click.DateTime`
  options and the range rules of `budget_range` (`--to` after today, or
  `--from` after `--to`, are usage errors, exit 2). Output via `tabulate`:

  ```
  date        source    stands for
  ----------  --------  ------------
  2026-10-30  rule      2026-10-30
  2026-11-27  observed  2026-11-30
  2026-12-22  observed  2026-12-30
  2027-01-29  forecast  2027-01-29
  ```

  An empty list prints `No payday from <from> to <to>`.
- **The verb `dates`** is not in `command-names.md`'s general list; the spec
  chose it. It is recorded there as a verb belonging to one concept (§12
  gap 5).
- Help: "List paydays in a range: observed, from the rule, and the next
  forecast."

---

## 6. Decision 5: `payday` caps follow the derived paydays (slice 189)

### 6.1 The boundary

```python
@dataclass(frozen=True, slots=True)
class Boundary:
    next_start: date               # the period ends the day before
    overdue_since: date | None     # the forecast that passed with no payday

def payday_boundary(history, after: date, today: date, calendar_on) -> Boundary:
    e = next_expected(history, after, calendar_on)
    if e.source is not PaydaySource.forecast:
        return Boundary(e.on, None)
    if e.on > today:
        return Boundary(e.on, None)                 # the forecast end
    # The forecast has passed. A payday by today closes the period there; a
    # passed forecast never becomes a boundary itself.
    n = e
    while n.source is PaydaySource.forecast and n.on <= today:
        n = next_expected(history, n.on, calendar_on)
    if n.source is not PaydaySource.forecast and n.on <= today:
        return Boundary(n.on, None)
    return Boundary(today + timedelta(days=1), e.on)    # runs through today
```

- **The loop ends:** each step moves at least one rule date forward, and it
  stops at the first date after today.
- **A history with no credits never yields a forecast,** so this returns
  exactly the old `next_payday`: rule-only ledgers keep their periods
  byte-for-byte. `next_payday` is deleted in 189 with its last caller.
- **Case 14 of §3.6** is why a forecast is a span's, not only the last
  span's: with a future-dated next entry, the running period still ends at
  the forecast of the entry in force.

### 6.2 `cap_periods` and `period_rows`

```python
@dataclass(frozen=True, slots=True)
class Period:
    start: date; end: date; cap: Decimal; short: bool
    overdue_since: date | None = None

def cap_periods(history, paydays: Sequence[PaydayChange], calendar_on,
                through: date, *, today: date) -> list[Period]
```

- `next_boundary(after)` returns a `Boundary`: `payday_boundary(...)` for
  `PaydayRule`, `Boundary(next_occurrence(...), None)` otherwise.
- `natural_end = boundary.next_start − 1`; `end = min(natural_end, span_end)`;
  `short` as today (`next_boundary(start − 1).next_start == start`, and
  `end != natural_end`); `overdue_since = boundary.overdue_since` only when
  `end == natural_end` (a period cut by the next cap entry is not the running
  one).
- **`today` is a required keyword, with no default.** `through` is
  `min(end, today)`, so `today` cannot be derived from it, and a default
  would silently drop the overdue state. The 18 direct test calls gain
  `today=` (mechanical).
- The loop needs no other change: an overdue period ends on today, so the
  next start is after `through` and generation stops. A forecast in the
  future ends the period the day before it, so the next start is after today
  too.
- `period_rows` passes `today=today`. `QueryBudget` loads the paydays with
  `observed_payday_history(ctx)` instead of `payday_history(...)`, still only
  when a cap entry is `payday`, before the calendar gate (RS §9 order kept).
- **Caps with their own rule are untouched:** their boundary is
  `next_occurrence`, as before. Nothing makes a cap follow payday by default.
- **`report spending`** reads no payday and does not change.
- **A cap entry dated on a passed forecast** starts a period that is `short`
  (it does not start on a payday) and overdue.

Worked (a `payday` cap from 2026-11-01, `start` `last workday` with `Salary`,
credits 11-27 and 12-22):

| Today | Rows | Note |
|---|---|---|
| 2027-01-02 | 11-01 – 11-26 (short), 11-27 – 12-21, 12-22 – 2027-01-28 | `partial day 12 of 38` |
| 2027-01-29, statement not yet imported | …, 12-22 – 2027-01-29 | `partial day 39 of 39, salary overdue since 2027-01-29` |
| 2027-01-29, after importing the 01-28 credit | …, 12-22 – 2027-01-27, 2027-01-28 – 2027-02-25 | `partial day 2 of 29` |

### 6.3 The marker

- **Wording:** `salary overdue since 2027-01-29`, the spec's example.
- **Where:** the `note` column of the running row of each `payday` cap, after
  the existing parts, joined with `, `. It is per row because it belongs to
  the period, and only `payday` caps can be overdue.
- **CLI only.** `budget_note` in `kohle/app/texts.py` is shared with the TUI,
  and issue 191 says the TUI shows no overdue marker; so `report_budget_cmd`
  appends the marker itself, from `row.period.overdue_since`. The TUI reads the
  same periods and ignores the field.
- **From the forecast day itself** (open question 2): `e.on ≤ today` is
  overdue, so on 29 January before the import the row is marked.
- `partial day N of N` stays on an overdue row: the period's length is "so
  far", and the spec allows no other change to `report budget`.

---

## 7. Decision 6: the `salary` sample (slice 190)

- `NetWorthHistory` calls `observed_payday_history(ctx)` instead of
  `payday_history(list_payday_entries_service(ctx))`. `NoStartPayday` still
  becomes `payday_missing`.
- `sample_dates` is unchanged in signature; it already calls `paydays(...)`,
  and since 188 takes `p.on` of the derived list. Forecasts are never in that
  list, so **no sample is taken on a forecast date, passed or not.**
- Observed paydays are sampled on the credit's date (the balance at the end of
  that day, as today); rule paydays only where no credit applies.
- **Byte-identical without an account:** credits are empty, so `paydays`
  yields today's rule dates. Guarded by `sample_dates_last_working_day_by.txt`,
  `net_worth_history_pre_sampling.txt` and the `net-worth-history` blocks of
  `pre_feature_baseline.txt`, all unedited.

Worked (`--role salary`, 2026-09-01 to 2027-01-31, §3.6 case 3 plus the
01-28 credit): samples on 09-30, 10-30 (rule), 11-27, 12-22, 01-28
(observed). None on 11-30, 12-30 or 01-29. Without the 01-28 import, none on
01-29 either.

---

## 8. Decision 7: the import's payday line (slice 191)

### 8.1 What "brings in an observed salary credit" means

**A date that is an observed payday after the import and was not one before
it.** Read as two sets of dates around the import:

```python
class ObservedPaydays(UnitOfWork[frozenset[date], PaydayReadError]):
    def execute(self) -> Result[frozenset[date], PaydayReadError]
        # every credit date of every span: observe(...) needs no calendar

@dataclass(frozen=True, slots=True)
class ClosedPeriod:
    payday: date
    account: str          # the name of the account of the entry whose span holds it
    start: date           # previous_payday(payday)
    end: date             # payday - 1

class ClosedPeriods(UnitOfWork[list[ClosedPeriod], PaydayDatesError]):
    def execute(self, before: frozenset[date], *, calendars) -> Result[list[ClosedPeriod], PaydayDatesError]
        # new = observed now - before; [] at once when empty, before any calendar use
```

- **Several credits in one statement** (a late import of two months): one
  line per newly observed date, ascending, each closing the period that ends
  the day before it, computed on the ledger after the import.
- **A credit on a date already observed** (a second credit that day) closes
  nothing new: no line.
- **Idempotent:** a re-import imports 0 entries, so the CLI skips the second
  read, and in any case `before == after`.
- **A credit into `Unclassified Income`** is not observed: no line. When it is
  reclassified later, the period closes on that read, but only `import`
  prints the line; `reclassify` and `classification-rules run` print nothing
  new (the spec: closing a month happens on import).
- **Undo of an import** re-dates everything on the next read and prints its
  usual line only.

### 8.2 Where in the flow

In `import_cmd` only, around the shared `import_statement_file`, which stays
unchanged so the TUI shows no line:

```python
before = ObservedPaydays(make_session()).execute()
res = import_statement_file(...)                       # its own transaction, as today
... raise on Err; click.echo(import_done_text(count)) as today
if before.is_ok and count > 0:
    closed = ClosedPeriods(make_session()).execute(before.unwrap(), calendars=load_calendar_plugins())
    for c in closed.unwrap_or([]): click.echo(f"Payday {c.payday} ({c.account}): period {c.start} – {c.end} closed")
```

- **Text:** `Payday 2027-01-29 (Salary): period 2026-12-30 – 2027-01-28 closed`,
  ISO dates, an en dash with spaces, as the spec writes it. The account is the
  payday entry's account (a parent when a parent was named), by its current
  name. Inline in `cli.py`: it is CLI-only wording.
- **No salary account set:** `ObservedPaydays` reads no line and returns the
  empty set; `ClosedPeriods` finds nothing new and returns `[]` before any
  calendar use. The output is exactly today's.
- **A refused derivation prints no line and does not fail the command.** The
  import has committed in its own transaction; a non-zero exit after a
  committed write would misreport it. A `NoStartPayday` (an account on a
  dated entry without a `start` entry), a missing calendar for a shifting rule
  or an unparseable stored rule leave the line out; `payday dates` and
  `report budget` refuse with the same error and say why (flagged, §11).
- **Not one snapshot:** the two reads and the import are three transactions.
  A competing writer between them could add or remove a credit; the line is
  output only and nothing is stored from it (RS §12, "reads are not one
  snapshot").
- **Cost:** with no account, one query on `payday_entries` before and after.
  With one, two reads of the salary subtree's lines, and one plugin load only
  when something new was observed (the import already loaded every entry
  point, so modules are cached).

---

## 9. Errors, summarised

See §5.2. No other error class is added. The pure derivation has no error
path: given a valid history and a total `calendar_on`, every function is
total.

---

## 10. The decision categories

### State and data lifecycle

- **`payday set`:** account validation and the write share one transaction,
  so the checked account cannot vanish between check and write; one `INSERT`,
  or one write of the changed columns, or nothing; one labelled group or
  none. Reversible and audited by the generic revert, one `update` op per
  changed column (`account_id` included), as the CRUD trail convention
  requires.
- **Nothing derived is stored.** Paydays, stood-for dates, forecasts, overdue
  state and closed periods are recomputed on every read from the live payday
  entries and the live journal lines. Importing out of order, undo and redo of
  an import, soft deletion, reclassification, and late or missing imports
  change them on the next read with no invalidation step and no new undo code.
- **A read is one transaction:** the loader runs inside the use case's
  context, so a report sees entries and lines from one state.
- **The import line is not atomic with the import** (§8.2). It reports; it
  stores nothing and locks nothing ("a closed period is not locked").
- **The migration** is additive and reversible while no entry has ever had an
  account (row and trail checked); it writes no group.

### Error propagation

- `payday.py` returns `NoStartPayday`, `InvalidRecurrence` (passed through
  from the parser) and `NotASalaryAccount`; services wrap infrastructure
  failures as `PaydayError`, `AccountError`, `JournalError`; the loader passes
  them up unchanged.
- **Changes of representation:** `NetWorthHistory` turns `NoStartPayday` into
  `payday_missing` (unchanged); `ClosedPeriods`' `Err` becomes "no line" in
  `import_cmd` (new, the one place an error is deliberately dropped, §8.2).
  Everywhere else errors reach the CLI unchanged and become a
  `ClickException`.
- **What each layer knows:** `recurrence.py` knows rules and `Calendar`;
  `payday.py`'s pure functions know dates, rules and credit dates, not
  accounts or sessions; the loader knows the services; only the CLI renders
  sources, the marker and the import line.

### Concurrency and ownership

- **Single-threaded,** as every command and the TUI's main thread are. No
  shared mutable state is introduced: the derivation is pure and holds no
  cache (`_public_holidays`' cache is unchanged, RS §12).
- **Concurrent writers** are serialised by SQLite. A competing `payday set`
  for the same new from-date fails on the live unique index as today.
- **Reads across the import line** are three transactions (§8.2), stated,
  not assumed.

### Reuse

Used, not reimplemented:

- `descendant_account_ids_service`, `account_lines_service` (the credit read);
  the live-row listener (soft-deleted entries and lines); `occurrences`,
  `next_occurrence`, the calendar lookup and the shifting-rule gate;
  `parse_recurrence`/`render_recurrence`; the `put_*_entry_service` shape;
  `budget_range` for `payday dates`; `check_cappable`'s check-in-order shape
  for `check_salary_account`; `UncappableAccount`'s message shape;
  `CapEntry`'s relationship + `joinedload` for the account name; the generic
  revert and its refusals (b) for the FK; `_refuse_if_unrepresentable`; the
  batch-mode FK migration of `a1cebfe54f33`.

Introduced for the next piece of work:

- `previous_occurrence`: the vocabulary had only "next".
- `next_expected` / `payday_boundary`: what `expected-payments` (it may read
  this forecast) and savings targets that name `payday` would call.
- `credit_dates`: "did this account receive money on that date", which
  `expected-payments` will need for other accounts too.

Considered and not factored: one `check_account_kind` for caps and payday
(different refusals, different accepted lists, two call sites); a generic
dated-entry service (RS §12, same reasons).

### Extension points

- **The derivation's contract** for later callers (`expected-payments`,
  savings targets): pure functions over `Sequence[PaydayChange]` from
  `observed_payday_history`, with `PaydaySource` and `Payday` as the result
  vocabulary. Stable as long as the three sources keep their meaning.
- **A later archive or delete command for accounts** must refuse while a live
  `payday_entries` row names the account; `live_referrers_service` already
  finds it.
- **Two employers at once, gaps without pay (`payday end`)**: non-goals.
  One account per entry; no hook is added.
- **No plugin extension point** is introduced.

### Build vs. buy

| Component | Decision | Evaluated, and what it could not do |
|---|---|---|
| Nearest rule date, previous occurrence | **Build** on kohle's own generator | `dateutil.rrule.before()/after()`: kohle rejected RRULE for rules (CS §3.2, BG §2.1: no calendar shift, no clamping, no rendering); a second rule engine would disagree with the first. |
| Credit netting | **Build** (a few lines) | SQL `SUM … GROUP BY` over `quantity`: the column is a `Numeric` stored by SQLite with REAL affinity rules, so a sum can lose exactness; a column-only select also needs re-verifying against the live-row filter (UD §5.2 risk). Netting the loaded `Decimal`s in Python has neither problem and the rows are few. |
| Credit read | **Reuse** existing services | — |
| Overdue state | **Build** | Nothing existing models "expected but not seen". |
| Storage | **Buy:** a nullable FK column via Alembic batch mode | A separate `payday_accounts` table: one account per entry, so a column; a setting or `config.toml`: refused by the spec (user's decision). |

### Abstractions introduced

| Abstraction | Forcing problem |
|---|---|
| `PaydayChange.account_id`, `.credits` | The derivation needs each entry's credits; the loader needs each entry's account. |
| `PaydaySource`, `Payday` | `payday dates` shows date, source and stood-for date; samples and caps must tell forecasts from paydays. |
| `credit_dates` | Reclassification is a reversing pair; the netting must be testable without a session. |
| `observe` | Credits must be attributed to spans, purely. |
| `observed_payday_history` | Three use cases need the same observed history; one place reads it. |
| `_stands_for`, `previous_occurrence`, `_longest_gap` | "Nearest" needs the rule date on both sides. |
| `paydays` (changed), `next_expected`, `previous_payday` | The range listing, "what comes next" (forecasts included) and "what came before" (the import line, `payday dates`). |
| `Boundary`, `payday_boundary` | A cap period's end depends on today and must carry the overdue date. |
| `Period.overdue_since` | The marker is per period; the CLI renders it, the TUI ignores it. |
| `check_salary_account`, `NotASalaryAccount` | A distinct refusal with the accounts that can. |
| `ListPaydayDates`, `ObservedPaydays`, `ClosedPeriods`, `ClosedPeriod` | One use case per command call; the line needs the closed period's data. |

Deliberately not introduced: a `PaydaySchedule` class (free functions over the
history, as RS §7.1); a stored closure or observed-payday table (spec); an
index on `journal_lines.account_id`; a default for `today`; a TUI marker or
import line; any change to `ImportStatement`.

### Alternatives rejected

1. **Raw credit lines with debits ignored** (the spec's literal words).
   Fails the spec's testable: a reclassification leaves the original credit
   live beside a same-day debit.
2. **Observing through classifications** (`final_account_id` in the salary
   subtree). Misses hand-recorded salary (`record` makes no classification),
   and couples paydays to the classification engine's internals.
3. **Netting per entry.** A correction is a separate entry, so per-entry
   netting still sees the original credit.
4. **Storing observed paydays or a closure record.** The spec forbids it, and
   every undo would need an invalidation step.
5. **`ImportStatement` returning the payday line.** Changes its result type
   at 123 test call sites and the TUI's, and needs calendar plugins inside the
   import use case.
6. **Finding the import's credits through its operation group.** Couples the
   CLI to the trail; the before/after diff is exact, cheap and idempotent.
7. **Nearest rule date limited to the entry's span.** Mislabels a late first
   salary and pushes the forecast a month too far (§3.3).
8. **A tie taking the later rule date.** Leaves a fallback payday half a
   period before the first credit and forecasts one and a half periods after
   the last.
9. **A credit suppressing the previous entry's rule date across an entry
   boundary** (case 13). Couples entries to each other; a dated entry is a
   deliberate change, and `--from start` avoids the case.
10. **A passed forecast cutting a closed period.** "A forecast date never
    becomes a payday by passing."
11. **An index on `journal_lines.account_id`.** One scan per read, of the
    kind reports already make; it would add a second schema change for no
    measured problem.
12. **One line per import, for the latest payday only.** Hides an earlier
    closed period when a statement brings two months.
13. **The marker inside `budget_note`.** The TUI would show it, which issue
    191 rules out.
14. **`payday dates` accepting a future `--to`.** Every future date would
    need its own source; the spec defines one forecast row and `report budget`
    already refuses a future `--to`.
15. **The salary account in `config.toml` or as a virtual sub-account.**
    Refused by the user in the spec.
16. **An `ON DELETE` action on the FK.** Rows are never physically deleted.
17. **Re-checking the account's type on every read.** No command changes a
    type or can move `Unclassified Income` under a salary account.
18. **Keeping `next_payday` returning a `date` beside `next_expected`.** Two
    near-identical walks; the caller needs the source.
19. **A `today` default in `cap_periods`.** Would silently drop the overdue
    state for a caller that forgets it.
20. **Failing the import command when the payday line cannot be derived.**
    The import has already committed.

---

## 11. Decisions beyond the spec, for the user to confirm

1. **A credit is a date on which the salary subtree nets to a credit**
   (§2.1). A debit never makes a payday, but a same-day debit offsets a credit,
   so a full same-day clawback cancels that payday. Needed for the spec's own
   reclassification testable.
2. **A tie takes the earlier rule date** (§3.3).
3. **A credit's stood-for date may lie outside its entry's span**, and entries
   never affect each other: a late credit just after a new dated entry leaves
   the previous entry's rule date as a payday too (§3.6 case 13).
4. **Forecasts belong to every span with credits,** not only the last; a
   passed forecast in a closed span neither cuts a period nor is listed by
   `payday dates` (§3.4, §6.1).
5. **`payday dates`' last row for a span without credits** is the next rule
   date after today, shown as `forecast` (§5.4).
6. **The overdue marker sits in the `note` column of each `payday` cap's
   running row,** CLI only; `partial day N of N` stays beside it (§6.3).
7. **An import that brings several credits prints one line per newly observed
   date** (§8.1). The spec says "one extra line" for one credit.
8. **A refused payday derivation leaves the import line out** and keeps exit
   0 (§8.2).
9. **`payday dates` refuses a `--to` after today** and prints `No payday from
   … to …` when empty (§5.4).
10. **The salary-account refusal lists the income accounts that can,** like
    the cap refusal (§5.2).
11. **The downgrade refuses on any `account_id` in the trail**, not only on
    rows that hold one now (§4.1).
12. **`recurrence.py` gains `previous_occurrence`,** and **`cap_periods` gains
    a required `today`** (§3.5, §6.2).
13. **Wording:** confirmation `…, account Salary`; list column `account`;
    label suffix ` --account Salary`; `payday dates` headers `date`, `source`,
    `stands for`.

---

## 12. Gaps in the spec and the issues

1. **"Debits to the account are ignored" conflicts with the reclassification
   testable,** because a reclassification is a reversing pair dated the
   original date (EC §7.1). Settled by netting (§2.1, §11 item 1).
2. **"Prints one extra line"** does not say what a statement with several
   salary credits prints (§11 item 7).
3. **Issue 191 carries "the TUI shows no … overdue marker",** a criterion of
   issue 189's behaviour. It forces the marker out of the shared
   `budget_note`; 189 must honour it, and a TUI test belongs there.
4. **"`report budget` shows `day 12 of 31`"**: the note actually reads
   `partial day 12 of 31`, and an overdue row reads `partial day N of N,
   salary overdue since …`.
5. **`dates` is not one of `command-names.md`'s verbs.** The spec chose
   `payday dates`; the page records it as a concept verb, and the `payday`
   group row gains the account and the dates.
6. **The spec's integration point "`next_payday` (sweep design §7)"** is
   replaced by `next_expected` and `payday_boundary`; `next_payday` is deleted
   in 189.
7. **The forecast is defined only for "the last credit"** of an entry; what a
   non-last span forecasts (a future-dated next entry) and what `payday
   dates` ends with on a rule-only ledger are not said (§11 items 4, 5).
8. **Issue 188 lists `docs/reports.md`,** but nothing in `reports.md`
   changes until the sample follows observed paydays in 190; by the spec's
   own docs rule it is updated in 190. 188 may add one cross-link from the
   salary-sample paragraph to `payday dates` at most.
9. **A dated entry with an account and no `start` entry:** the spec does not
   say what the import line does; `payday dates` and `report budget` refuse
   with `NoStartPayday`, and the import line is left out (§8.2).
10. **The three open questions** are still listed in the frozen spec; the
    user chose each default (header).

---

## 13. Slices: files, test layers and risks

Layers: **L1** pure; **L2** use case on the `session` fixture; **L3** CLI
through `CliRunner`; **M** migration on a file ledger; **G** the permanent
guards; **D** checked docs examples; **F** the oracle fixtures.

### 188: `--account`, the derived paydays and `payday dates`

- **Production:** §4 (model, migration, `HEAD_REVISION`), §5.2 errors,
  `payday_services.py`, `previous_occurrence` and `_longest_gap`,
  `payday.py` (§3, §5.1, §5.4; `next_payday` stays until 189), the one-line
  `.on` in `sample_dates`, the CLI (§5.3, §5.4).
- **Docs:** `docs/budgeting.md` Payday section (`--account`, the account
  rules, observed/rule/forecast, stood-for dates, reclassifying a bonus, the
  `payday list` example gains its column, a `payday dates` example built on
  `docs/examples/statement.csv`, whose salary credits fall on 2026-04-28 and
  05-28); `dev/docs/command-names.md` (the `payday` row; `dates` among the
  concept verbs); `AGENTS.md` (proposed: "Payday is an effective-dated rule in
  `payday_entries` that may name a salary account. Within an entry's span
  every date on which that account's subtree nets to a credit is an observed
  payday; the rule fills in before the first credit and forecasts after the
  last. `kohle/use_cases/payday.py` derives them on every read and stores
  nothing.").
- **L1** `test_payday.py`: every row of §3.6 through `paydays`,
  `next_expected` and `previous_payday`; `credit_dates` against §2.1's table
  (reversing pair, child move, same-day pair, debit only, two units);
  `observe` for credits before a from-date and after the next entry; the
  tie; spans clamped by `start`. `test_recurrence.py`: `previous_occurrence`
  equals the last of `occurrences` for every kind in `KINDS` (the 36 rules
  of `occurrences_monthly_kinds.txt` plus `every`/`yearly`) on every day of
  2000–2040 under a BY→NI history.
- **L2:** `SetPayday` with an account: create; replace clears an omitted
  account; one `update` op per changed column; no-op writes no group; each
  refusal (missing, `Unclassified Income`, expense, asset; the accepted list;
  none exist); a parent accepted; labels. Undo/redo of a create and of an
  account change; undo of `account add Salary` refused naming the payday
  group; redo refused after the account's creation was undone.
  `ListPaydayDates` on a ledger: an import with a rule to `Salary` is
  observed; `reclassify → Bonus` removes it; an import into `Unclassified
  Income` is not observed until reclassified; undoing the import removes it;
  an out-of-order import falls into place; the calendar gate (a `day 25`
  payday with no calendar succeeds); `NoStartPayday`.
- **L3** `test_payday_cli.py`: `--account` confirmation and refusals (exit 1,
  nothing written); `payday list` with `-`; `payday dates` default range under
  `pin_today`, `--to` after today and `--from` after `--to` (exit 2, no
  session), the forecast row, the spec example (credit 2026-12-22, stands for
  12-30, forecast 2027-01-29).
- **M:** upgrade keeps rows with `NULL`, the index keeps its `WHERE`
  (`sqlite_master.sql`) and its live-only uniqueness; downgrade round trip;
  downgrade refused with an account on a live row, on a soft-deleted row, and
  with only an `account_id` trail op.
- **G:** `test_reader._read_argv` += `payday dates`; `test_live_rows`:
  `_READ_ARGV` += `["payday", "dates", "--from", "2026-01-01"]`, the `built`
  fixture's payday write gains `--account Salary` (the oracle ledger has a
  `Salary` credit on 2026-01-02), and the `payday_entries` ghost gains that
  `account_id`, so a soft-deleted entry or line that leaked into the credit
  read changes `payday dates`; `test_command_structure` (the group help lists
  `dates`; reference anchors); `test_price_guards` already covers `payday.py`
  (its new imports are price-free); the write guard covers `account_id` with
  no change.
- **F:** none change. No oracle script runs `payday list` or sets an account
  (checked: `pre_feature_baseline.SCRIPT`, `undo_baseline`, `tui_wiring`).
  `docs/budgeting.md`'s `payday list` example is the only output that changes,
  and it changes in this slice.

### 189: `payday` caps follow the derived paydays

- **Production:** `Boundary`, `payday_boundary`; `next_payday` deleted;
  `Period.overdue_since`; `cap_periods(…, *, today)`; `period_rows`;
  `QueryBudget` on the loader; the marker in `report_budget_cmd`.
- **Docs:** `docs/budgeting.md`: the running period's forecast end, the
  overdue marker from the forecast day, and that a passed forecast never
  becomes a payday. A docs ledger with payday `day 15` and the statement's
  05-28 credit (stands for 05-15) is overdue since 2026-06-15 on
  `DOCS_TODAY` 2026-06-17, which shows the marker.
- **L1** `test_budgeting.py`: §6.2's worked table; the forecast end; overdue
  on the forecast day itself; a passed forecast followed by a payday by today
  closes the period there (case 14); `overdue_since` dropped when a cap entry
  cuts the period; `short` for a cap dated on a passed forecast; equivalence:
  on a credit-less history `payday_boundary` equals the old `next_payday` for
  every day of 2020–2030 (kept as a test after the old function is deleted,
  against `occurrences`); the 18 existing calls gain `today=`.
- **L2/L3** `test_budgeting_cli.py`: the note with and without the marker;
  a `day 1` cap beside a `payday` cap is unchanged; `report spending`
  unchanged; the TUI budget view shows `day N of M` with no marker (the issue
  191 criterion, tested here because 189 adds the marker).
- **F:** none (no oracle has a `payday` cap).

### 190: the `salary` sample

- **Production:** `NetWorthHistory` on the loader.
- **Docs:** `docs/reports.md`: the sample is taken on observed paydays where a
  salary account is set, on rule dates elsewhere, never on a forecast.
- **L1** `test_salary_sample.py`: §7's worked case through `sample_dates`;
  no sample on a passed forecast.
- **L2:** samples move with a reclassification and with undoing an import;
  `payday_missing` unchanged.
- **L3:** `--role salary` with an account.
- **F:** `sample_dates_last_working_day_by.txt`,
  `net_worth_history_pre_sampling.txt`, `pre_feature_baseline.txt`,
  `undo_baseline.txt`, `tui_wiring_baseline.txt` pass unedited; this is the
  slice's acceptance gate.

### 191: the import line

- **Production:** `ObservedPaydays`, `ClosedPeriod`, `ClosedPeriods`;
  `import_cmd`.
- **Docs:** `docs/budgeting.md`: an import example with a rule to `Salary`
  and `--account Salary`; importing `statement.csv` prints two lines
  (`Payday 2026-04-28 (Salary): period 2026-03-31 – 2026-04-27 closed` and
  `Payday 2026-05-28 (Salary): period 2026-04-28 – 2026-05-27 closed`, under
  `last workday` and the docs ledger's `DE-BW`), and re-importing prints none.
- **L3** `test_import_statement_cli.py` (or `test_payday_import.py`): one
  credit, one line; two credits, two lines ascending; a re-import, no line;
  no account set, output identical to the same import with no payday entry;
  a credit into `Unclassified Income`, no line, and no line from the later
  `reclassify`; a credit on an already observed date, no line; no `start`
  entry, no line and exit 0; the TUI import shows no line.
- **F:** the oracle imports set no account, so their blocks are unchanged.

### Risks

1. **The netting is load-bearing.** If corrections were ever dated other than
   the original entry's date, reclassified credits would reappear as paydays.
   The L2 "reclassify → Bonus" test pins it.
2. **Batch mode and the partial index:** recreated explicitly; the M test
   reads `sqlite_master`.
3. **Test churn:** `cap_periods(…, today=)` at 18 sites in `test_budgeting.py`;
   `paydays()` returns `Payday`s (its direct calls in `test_payday.py` and
   `test_salary_sample.py` take `.on`); `SetPayday` at 3 sites.
   Mechanical, and no expected value changes.
4. **`payday_history` alone gives an unobserved history.** A new caller that
   skips the loader silently follows the rule only. After 190 only the loader
   and the tests call it.
5. **A misclassified mid-month bonus left in `Salary` pushes the forecast a
   month** (case 9). Accepted by the spec (no thresholds); `payday dates`
   shows it.
6. **A parent account named as salary account observes every child,** a
   bonus child included. Documented: name the account that receives salary
   only.
7. **The overdue row's length is "so far"** (`partial day N of N`), and the
   TUI's chart paces it as fully elapsed. TUI changes are a non-goal.
8. **Extra reads on every import** when an account is set (§8.2), and on
   every `payday` cap budget and every history: one scan of
   `journal_lines` each.
9. **Future-dated credits** (a `record` dated ahead) are observed paydays on
   their date; `payday dates` would end with one as its last row.
10. **The import line can be silent on a refused derivation** (§8.2); the
    refusal shows on `payday dates` and `report budget`.
