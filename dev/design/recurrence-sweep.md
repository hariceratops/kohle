# Design: Recurrence sweep (payday as a dated rule, calendars as plugins)

Spec: `dev/specs/recurrence-sweep.md` (frozen). Issues: `dev/issues/182`–`187`.

Precedents, cited by short name:

- **CS**: `dev/design/configurable-net-worth-sampling.md` (the recurrence
  vocabulary, `state_entries`, `state_lookup`, the sampling list)
- **BG**: `dev/design/budgeting.md` (the ascending generator, `cap_entries`,
  `cap_periods`, the shifting-kind refusal gate)
- **UD**: `dev/design/undo-delete-edit.md` (labels, soft delete, live
  uniqueness, the generic revert)
- **PF**: `dev/design/price-fetcher-plugin.md` (plugin kinds in one entry-point
  group, plugins loaded by the app layer and handed to use cases)

Layering stays `app -> use_cases -> services -> infrastructure/domain`, with
`kohle/plugin/` holding leaf contract modules that any layer may import. Only
services touch a `Session`. Functions return `Result[T, E]`.

**Upstream state this design assumes.**

- The spec is in `dev/specs/`, so it is frozen. It and issues 182–187 are
  untracked in git; the inbox brief is deleted in the working tree.
- The spec still lists three open questions. This design takes each stated
  default: the calendar is chosen by the ledger's dated `workday-calendar`
  history, not by `config.toml`; a ledger with no payday history shows
  `mid-month` rows only with a note; only the German plugin ships. §15 lists
  them with the gaps found.
- **This reverses the brief's "a calendar plugin: not now"** (issue 183). It
  also supersedes CS §13 "No plugin extension point is introduced" and CS §3.4
  (`is_working_day` as the one place a calendar source would change).
- The spec's slice 2 is split by the issues into 183 (interface, no visible
  change) and 184 (ISO codes and the migration). This design follows the
  issues.

---

## 1. Summary of the shape

| Concern | Decision | § |
|---|---|---|
| The calendar interface | `Calendar`, an ABC with one method, `is_closed(day) -> bool`, in the leaf module `kohle/plugin/calendar_plugin.py`. Weekends are the calendar's answer too. Nothing names pay, a state or a country. | 2.1 |
| How plugins provide calendars | `CalendarPlugin` ABC: `name` (the country part of a code, e.g. `DE`), `subdivisions`, `calendar(subdivision \| None) -> Calendar`. A third kind in the `kohle.plugins` entry-point group, loaded by `load_calendar_plugins()` in `plugin_manager`. | 2.2 |
| How recurrence gets it | `state_on: Callable[[date], str]` becomes `calendar_on: Callable[[date], Calendar]`. The shift loop asks `calendar_on(unshifted).is_closed(day)`. `recurrence.py` imports only `Calendar`. | 2.3 |
| Where plugins are loaded | The app layer only (CLI command bodies; `KohleApp.__init__` for the TUI), passed to use cases as a keyword-only `calendars: Mapping[str, CalendarPlugin]`, as PF hands price plugins in. | 2.4 |
| Choosing the plugin | `code.partition("-")[0]` looked up by plugin `name`; the code is the entry in force on the unshifted date. Resolved once per entry when the lookup is built. | 2.5 |
| 24/31 December | Inside the German calendar's `is_closed`, in the bundled plugin `kohle/app/plugins/kohle_german_calendar.py`. Only a German code yields a German calendar, so the closing applies only while one is in force. | 3 |
| Byte-identical German behaviour in 183 | Same predicate, same `holidays` call, same cache. Stored codes stay bare in 183 and are read as `DE-<code>`. Every oracle fixture and docs example passes unedited. | 3.2 |
| Calendar storage (184) | `state_entries(state)` becomes `calendar_entries(code)`, codes rewritten `BY` to `DE-BY` **losslessly**, audit trail rewritten with them. The destructive latitude is not needed here. | 6.1 |
| Payday storage (185) | `payday_entries(effective_from, rule, employer)`, shaped like the calendar table, partial unique index on live `effective_from`. | 6.2 |
| Sampling list (186) | On an existing ledger, the current list's one `salary:` rule becomes the `start` payday entry; it is dropped instead when it cannot be read as a payday rule or a `start` payday already exists. A new ledger (`init`) gets no payday entry. Every stored list then loses its `salary:` items; a list left empty becomes `mid-month: day 15`. `Role.salary` stays for the report and the TUI. | 6.3 |
| `payday` cap rule (187) | `cap_entries.rule = 'payday'`, no migration (rules are stored as user syntax, CS §2.2). `CapRule = Recurrence \| PaydayRule`. | 8 |
| Revisions | `e6c1b8d4a357` (head today) → 184 `<rev>_calendar_codes` → 185 `<rev>_payday_entries` → 186 `<rev>_sampling_without_salary`. 182, 183 and 187 add none. | 6 |
| `last <weekday>` (182) | New kind `LastWeekday(weekday)`, a `Monthly` member that shifts. | 4 |
| Missing histories | Calendar: as today (history refuses always, budget only when a shifting rule is evaluated). Payday: budget refuses only with a `payday` cap; the history shows `mid-month` rows and a note. | 9 |
| Undo/redo of payday writes | Nothing new: the generic revert of UD §6 covers a soft-deletable table with a live-unique key. Labels `payday set <from> <rule>[ --employer <name>]`. | 7 |

New files:

| File | Contents | Slice |
|---|---|---|
| `kohle/plugin/calendar_plugin.py` | `Calendar`, `CalendarPlugin` | 183 |
| `kohle/app/plugins/kohle_german_calendar.py` | `GermanCalendarPlugin`, `_GermanCalendar`, `_public_holidays` | 183 |
| `kohle/use_cases/workday_calendar.py` | replaces `bundesland.py`: codes, `calendar_lookup`, `SetWorkdayCalendar`, `ListWorkdayCalendar` | 184 |
| `kohle/services/calendar_services.py` | replaces `state_services.py` | 184 |
| `kohle/use_cases/payday.py` | `PaydayChange`, `payday_history`, `paydays`, `next_payday`, `PaydayRule`, `SetPayday`, `ListPaydays` | 185 (`PaydayRule` 187) |
| `kohle/services/payday_services.py` | list, create, update, put | 185 |
| three migrations | §6 | 184, 185, 186 |
| `tests/test_german_calendar.py`, `tests/test_calendar_plugin_contract.py`, `tests/test_workday_calendar.py`, `tests/test_payday.py`, `tests/test_payday_cli.py` | §13 | 183–187 |

---

## 2. Decision 1: the calendar interface and its injection

### 2.1 `Calendar`

```python
# kohle/plugin/calendar_plugin.py — a leaf: stdlib imports only, like importer_plugin.py
class Calendar(ABC):
    """Which days are closed. A closed day is one on which nothing settles:
    a weekend, a public holiday, a bank or exchange closing day."""

    @abstractmethod
    def is_closed(self, day: date) -> bool:
        """True when `day` is closed. Pure and deterministic: the same day gives
        the same answer for the life of the process, with no I/O."""
```

- **One question, nothing else.** It does not know about pay, states,
  subdivisions or codes. An exchange calendar later is
  `is_closed(day) = day.weekday() in x.weekend or day in x` over
  `holidays.financial_holidays("XETR")`. Checked against holidays 0.106:
  `XETR` has `weekend == {5, 6}`, holds 2026-12-24 and does not hold Ascension
  (2026-05-14), which is exactly the spec's example of how exchange closings
  differ.
- **Weekends belong to the calendar.** Today `is_working_day` hard-wires
  Saturday and Sunday. A calendar that says which days are closed must own
  that answer, or a Friday–Saturday weekend, or an exchange, cannot be
  expressed. `holidays` already models it per country (`weekend`).
- **The contract states that some day in any seven consecutive days is open.**
  The shift loop has no guard (CS §3.3, "a real calendar has a working day
  within days"). With third-party calendars that becomes a contract term, like
  PF's "a plugin bug is not caught": a calendar that closes every day hangs
  the report, and kohle does not defend against it (§14, alternative 15).
- **An ABC, not a `Protocol` or a bare `Callable[[date], bool]`,** for the same
  reason the other plugin contracts are ABCs: `writing-plugins.md` renders the
  contract from the class docstrings (`::: kohle.plugin.calendar_plugin.Calendar`).

### 2.2 `CalendarPlugin`

```python
class CalendarPlugin(ABC):
    """Workday calendars for one country, chosen by the country part of a
    `workday-calendar` code (`DE` in `DE-BY`).

    Rules:
    - No I/O or heavy imports at import or in `__init__` or `calendar()`: every
      command that needs a calendar imports every entry point.
    - No state between calls.
    - `calendar(None)` is the country as a whole; `calendar(s)` is called only
      with an `s` from `subdivisions`.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """ISO 3166-1 alpha-2 code, e.g. `DE`. Unique among calendar plugins."""

    @property
    @abstractmethod
    def subdivisions(self) -> Sequence[str]:
        """ISO 3166-2 subdivision parts accepted after `<name>-`, e.g. `BY`."""

    @abstractmethod
    def calendar(self, subdivision: str | None) -> Calendar: ...
```

- **`name` is the country, as importer and price plugins are keyed by
  `name`.** `plugin_manager`'s "Duplicate plugin name" rule then means one
  plugin per country, so the choice is never ambiguous.
- **`subdivisions` exists because the refusals need it:** "an unknown
  subdivision is refused with the accepted codes listed", and a bare `BY` is
  refused with the hint `DE-BY`, which needs to know that `BY` is a German
  subdivision.
- **Why two types and not `plugin.is_closed(day, subdivision)`.** The ledger's
  history holds several codes over time, and the recurrence code must ask one
  question per date without knowing about codes. A calendar bound to its
  subdivision is that question. The exchange calendar of a later brief is a
  `Calendar` reached by a different finder (a unit's exchange code); it shares
  `Calendar`, not `CalendarPlugin`. That brief decides whether exchange
  calendars are their own plugin kind.

### 2.3 Recurrence takes the calendar

`kohle/use_cases/recurrence.py`:

```python
def occurrences(rule: Recurrence, start: date, end: date,
                calendar_on: Callable[[date], Calendar]) -> list[date]
def next_occurrence(rule: Recurrence, after: date,
                    calendar_on: Callable[[date], Calendar]) -> date

# in _ascending, the month-based branch:
if shifts(rule):
    calendar = calendar_on(found)              # the calendar in force on the unshifted date
    while calendar.is_closed(found):
        found -= timedelta(days=1)
```

- **Removed:** `_public_holidays`, `is_working_day`, the `holidays`
  `TYPE_CHECKING` import. The module names no country and no package.
- **Unchanged contract** (CS §13): a kind that does not shift never calls
  `calendar_on`. So a list of `day`, `last day`, `every` and `yearly` kinds
  still never imports `holidays`, and the two subprocess tests in
  `test_recurrence.py` still hold.
- **The price guard still holds:** `kohle.plugin.calendar_plugin` imports
  nothing from kohle, and `recurrence.py` never imports `plugin_manager`
  (which imports `price_plugin`).
- `sample_dates`, `cap_periods` and `period_rows` rename their parameter to
  `calendar_on`; their bodies do not change.

### 2.4 Where plugins are loaded, and how they reach the use cases

```python
# plugin_manager.py
def _load[P: (StatementImporterPlugin, PriceFetcherPlugin, CalendarPlugin)](kind: type[P]) -> dict[str, P]
def load_calendar_plugins() -> dict[str, CalendarPlugin]
```

The kind check becomes "is not a StatementImporterPlugin, PriceFetcherPlugin
or CalendarPlugin" (still `TypeError`).

Use cases receive the mapping as a keyword-only argument with no default:

| Use case | Signature after this sweep |
|---|---|
| `QueryBudget` | `execute(start, end, today, *, calendars)` |
| `NetWorthHistory` | `execute(start, end, max_age_days, role=None, *, calendars)` |
| `SetWorkdayCalendar` (184) | `execute(effective_from, code, *, calendars)` |
| `validate_init_file` (184) | `validate_init_file(raw, calendars)` |

Callers:

- **CLI:** `report budget`, `report net-worth-history`, `workday-calendar set`
  and `init` call `load_calendar_plugins()` in their bodies (after Click has
  parsed, so a usage error or a reader refusal loads nothing) and pass the
  result. `cli.py` imports it into its own namespace, so tests monkeypatch
  `kohle.app.cli.cli.load_calendar_plugins`, as PF does for price plugins.
- **TUI:** `KohleApp.__init__` sets `self.calendars = load_calendar_plugins()`
  once; the budget and net-worth views pass `calendars=self.kohle.calendars`.
  The constructor signature is unchanged, so the 25 test sites that build
  `KohleApp(...)` stay as they are.

Why the app layer and not the use cases (§14, alternative 1): use cases never
discover plugins today (`SetPriceSource` is given plugin names,
`call_price_plugins` the mapping); `plugin_manager` imports `price_plugin`, so
a use case that loads plugins breaks the price guard for `budgeting.py`,
`sampling.py` and `recurrence.py`; and tests inject a fixed mapping instead of
depending on installed entry points.

### 2.5 Choosing the plugin from the code in force

```python
# kohle/use_cases/workday_calendar.py (184; bundesland.py in 183)
def calendar_lookup(
    entries: Sequence[CalendarEntry], calendars: Mapping[str, CalendarPlugin]
) -> Result[Callable[[date], Calendar], NoStartCalendar | UnknownCalendarCode]:
    """`entries` oldest first. Err unless the first is START, or when a stored
    code has no installed plugin or an unknown subdivision."""
```

- Each entry is resolved once: `country, _, sub = code.partition("-")`,
  `calendars[country].calendar(sub or None)`. The closure is
  `lambda day: resolved[bisect_right(froms, day) - 1]`, CS §7.3's shape.
- **Every entry is resolved, not only those a query reaches,** so the refusal
  is deterministic and the fix is one command or one install (BG §4.5's
  reasoning for checking every cap entry).
- **A stored code with no installed plugin refuses at read time** with the same
  `UnknownCalendarCode` the setter gives. That is the reader device without the
  plugin, or a plugin uninstalled after use. It is refused, not crashed, under
  the same gate as the missing-`start` refusal (§9).
- **In 183 only,** codes are still bare Bundesland codes, and the lookup
  resolves `f"DE-{entry.state}"`. That one expression is the 183 shim; 184's
  migration makes it permanent and deletes it.

---

## 3. Decision 2: the German plugin and the 24/31 December closing

### 3.1 The plugin

```python
# kohle/app/plugins/kohle_german_calendar.py
# Written out because `holidays.Germany.subdivisions` also lists "Augsburg",
# a city, which is not a Land.
_LAENDER = ("BB", "BE", "BW", "BY", "HB", "HE", "HH", "MV",
            "NI", "NW", "RP", "SH", "SL", "SN", "ST", "TH")

class GermanCalendarPlugin(CalendarPlugin):
    """The workday-calendar codes DE and DE-BB … DE-TH: German public holidays,
    national or per Land, and the banks' closing on 24 and 31 December."""
    name = "DE"; subdivisions = _LAENDER; calendar(sub) -> _GermanCalendar(sub)

@dataclass(frozen=True, slots=True)
class _GermanCalendar(Calendar):
    subdivision: str | None

    def is_closed(self, day: date) -> bool:
        return (
            day.weekday() >= 5
            or day in _public_holidays(self.subdivision)
            # German banks close on 24 and 31 December, so pay moves before them.
            or (day.month, day.day) in {(12, 24), (12, 31)}
        )

@functools.cache
def _public_holidays(subdivision: str | None) -> "holidays.HolidayBase":
    # Imported here: it costs ~0.19 s, which every other command would pay.
    import holidays
    return holidays.country_holidays("DE", subdiv=subdivision)
```

- Registered in `pyproject.toml` under `[project.entry-points."kohle.plugins"]`
  as `kohle-german-calendar = "kohle.app.plugins.kohle_german_calendar:GermanCalendarPlugin"`,
  beside the bundled importers and price plugins.
- **The 24/31 rule lives only here.** No other calendar carries it, so "it
  applies only while a German code is in force" holds by construction: a
  ledger on `DE-BY` until 2026 and on `FR-75` from 2027 (with a French plugin
  installed) shifts around 31 December 2026 and not around 31 December 2027.
  `country_holidays("DE")` does not hold 24 December (checked), so the rule
  cannot come from `holidays`.
- **`DE` alone** gives `country_holidays("DE", subdiv=None)`, national
  holidays only, plus weekends and the closing.
- `STATES` and its contract test (`test_sampling.py`) move here in 184 as
  `_LAENDER`. In 183, `bundesland.STATES` still validates `workday-calendar
  set`, so the tuple exists twice for one slice; 184 deletes `bundesland.py`.

### 3.2 How 183 stays byte-identical

- `_GermanCalendar(s).is_closed(d)` is `not is_working_day(d, s)` written
  out: the same three conditions, the same `country_holidays` call, the same
  `functools.cache`. Nothing about German dates can move.
- Stored codes stay bare in 183 and are read as `DE-<code>` (§2.5), so no
  migration, no output text and no label changes in 183.
- **The acceptance gate for 183** is that these pass with no edit to the
  fixture or to the expected output:
  - `tests/fixtures/occurrences_monthly_kinds.txt` (36 month-based rules, BY
    and BY→NI histories, 2000–2040), the strongest guard of the shift;
  - `sample_dates_last_working_day_by.txt` and
    `net_worth_history_pre_sampling.txt`;
  - `pre_feature_baseline.txt`, `undo_baseline.txt`, `transfer_baseline.txt`,
    `tui_wiring_baseline.txt`;
  - every checked example in `docs/`.
- **What the tests do have to change in 183, and why** (§15 item 2): the
  spec replaces `state_on` with a calendar, so the pure tests that inject a
  function returning `"BY"` change that helper (`_by`, `_history_state`, the
  `lambda _: "BY"` in `test_budgeting.py` and `test_pre_feature_equivalence.py`)
  to return `GermanCalendarPlugin().calendar("BY")`; the `is_working_day` table
  moves to `test_german_calendar.py` as `is_closed` with the same rows; the
  `state_lookup` tests become `calendar_lookup` tests; and direct calls of
  `NetWorthHistory` and `QueryBudget` gain `calendars=`. No expected date,
  figure, message or fixture changes. That commit changes nothing else.

---

## 4. Decision 3: `last <weekday>` (182)

```python
@dataclass(frozen=True, slots=True)
class LastWeekday:
    weekday: int                      # 0 = mon

Monthly = Day | Workday | NthWeekday | LastWeekday | LastWorkday | LastDay
KINDS = ("day N", "workday N", "<nth> <weekday>", "last <weekday>",
         "last workday", "last day", "every N days|weeks|months from YYYY-MM-DD", "yearly MM-DD")
```

- **Parser.** In `parse_recurrence`'s `match`, after `["last", "workday"]` and
  `["last", "day"]`:
  `case ["last", weekday] if weekday in _WEEKDAYS: return Ok(LastWeekday(_WEEKDAYS.index(weekday)))`.
  The catch-all `["last", *_]` stays, with the new expected text
  `last workday, last day or last <weekday> with a weekday mon, tue, wed, thu, fri, sat or sun`.
  The old hint ("for a weekday use 1st, 2nd, 3rd or 4th") is gone, as the
  issue asks.
- `[_, weekday] if weekday in _WEEKDAYS` (`5th fri`) now says
  `an ordinal 1st, 2nd, 3rd, 4th or last before the weekday`.
- **A separate kind, not `NthWeekday(nth=5)` or `nth=-1`.** The last
  Thursday is the 4th or the 5th, so no fixed ordinal is right, and a sentinel
  ordinal would need its own branch in render and `_unshifted` anyway.
- `render`: `last {wd}`. `_unshifted`: `date(y, m, last - (calendar.weekday(y, m, last) - wd) % 7)`.
  `shifts`: `True`, like `NthWeekday`.
- **The no-sort invariant of BG §2.4 still holds:** consecutive unshifted last
  weekdays are 28 or 35 days apart, and a shift is at most 5 days, so the
  generator stays strictly ascending. A test checks all seven over 2000–2040
  under a BY→NI history.
- **Every parser accepts it with no change of its own:** caps and sampling go
  through `parse_recurrence`, and so will payday (185).
- No migration: stored rules are user syntax (CS §2.2).

Facts the tests pin (all under BY):

| Rule | Month | Lands on | Why |
|---|---|---|---|
| `last thu` | 2026-10 | 29th | five Thursdays; `4th thu` lands on the 22nd |
| `last thu` | 2025-05 | 28th | 29 May 2025 is Ascension Day |
| `last thu` | 2026-12 | 30th | 31 December closing |
| `last sun` | 2026-03 | 27th (Fri) | a Sunday is closed, so it shifts like `4th sun` |

---

## 5. Decision 4: country-qualified codes (184)

### 5.1 Validation

```python
def accepted_codes(calendars: Mapping[str, CalendarPlugin]) -> list[str]:
    # plugins by name; each gives its name, then name-sub for each subdivision
def validate_calendar_code(value: object, calendars) -> Result[str, InvalidCalendarCode]
```

1. `value` in `accepted_codes` → `Ok(value)`.
2. A string equal to some plugin's subdivision (`BY`) → `UnqualifiedCalendarCode(value, ["DE-BY"])`:
   `workday calendar 'BY' has no country; write DE-BY`.
3. Anything else (`DE-XX`, `FR-75` with no French plugin, `de-by`, `1`) →
   `UnknownCalendarCode(value, accepted)`:
   `unknown workday calendar 'FR-75'; accepted: DE, DE-BB, …, DE-TH`. With no
   calendar plugin installed it ends `; no calendar plugin is installed`.

- **Case-sensitive,** as `STATES` was (CS §4.1): one spelling per code, and the
  list in the error shows it.
- **Takes `object`,** as `validate_state` did, so TOML's
  `workday-calendar = 1` gets the same message.
- **Shared** by `workday-calendar set` and `init.toml`, like `validate_state`.
- Codes stay `str`; no `CalendarCode` class (§12).

### 5.2 The group's meaning and wording

| Where | Today | After 184 |
|---|---|---|
| group help | The state whose public holidays count as non-workdays. | The employer's payroll calendar that decides workdays. |
| `set` argument | `STATE` | `CODE` |
| `--from` help | the first day the state applies | the first day the calendar applies |
| confirmation | `Set state from start to BY` | `Set workday calendar from start to DE-BY` |
| `list` header | `from  state` | `from  calendar` |
| empty `list` | `No state recorded; …` | `No workday calendar recorded; run `kohle-cli workday-calendar set --from start <code>`` |
| label | `workday-calendar set start BY` | `workday-calendar set start DE-BY` |
| `dev/docs/command-names.md` row | The state whose public holidays decide workdays | The employer's (payroll) calendar that decides workdays, not where you live |

### 5.3 `init.toml`

The spec does not mention `init`, but `init` writes the `start` entry of this
history, so it must take an ISO code (§15 item 3). The key becomes
`workday-calendar` (`workday-calendar = "DE-BW"`), the group's name, because
`state` names exactly the meaning the spec retires.

- `InitFile.state` becomes `InitFile.calendar`; `validate_init_file(raw, calendars)`
  validates it with `validate_calendar_code`.
- An old file's `state = "BW"` fails with the existing
  `UnknownInitKey`: `unknown key 'state'; known keys: workday-calendar`. Then
  `workday-calendar = "BW"` gets the `DE-BW` hint. No special case is added.
- `StartStateDiffers` becomes `StartCalendarDiffers` with the same two
  messages reworded ("has workday calendar DE-BY from the start but init.toml
  says DE-BW; …`kohle-cli workday-calendar set --from start DE-BW` does").
- `StateNotASetting` (`setting set state`) is left as it is: it still points to
  `kohle-cli workday-calendar set`.
- Follow-ons in 184: `tests/docs_examples.py` `INIT_TOML`, every
  `write_init_toml('state = "BW"\n')` in the tests, `docs/getting-started.md`,
  `docs/index.md` line 43, `dev/beta-sandbox.sh` line 49,
  `docs/demo/taste.tape` line 18 (and the GIF it records, §16 risk 12).

### 5.4 One ledger across a move abroad

`workday-calendar set --from 2027-01-01 FR-75` is one dated entry. With a
French plugin installed, paydays and cap boundaries from 2027 shift under its
calendar, and earlier ones stay under `DE-BY`. Without one, the command is
refused with the accepted codes, and nothing is written. The test uses a stub
plugin installed through the patched entry points, the
`test_third_plugin_binds_and_fetches_without_core_changes` pattern (§13).

---

## 6. Decision 5: storage and migrations

Revision chain: `e6c1b8d4a357` → **184** `<rev>_calendar_codes.py` → **185**
`<rev>_payday_entries.py` → **186** `<rev>_sampling_without_salary.py`.
`HEAD_REVISION` in `kohle/db/schema.py` moves in each of those slices.
`test_migration_downgrade.py` gains `BEFORE_CALENDAR_CODES = "e6c1b8d4a357"`,
`BEFORE_PAYDAY_ENTRIES = <184's>`, `BEFORE_SAMPLING_WITHOUT_SALARY = <185's>`.
186's conversion writes into `payday_entries`, so 185 must come before it;
the chain above is that order, and 185 and 186 are never one revision.
Migrations import no kohle code (CS §14: an old script must not depend on
evolving app code), so each carries its own literals. The one exception is
186's use of the recurrence parser (§6.3).

### 6.1 184: `calendar_entries`, ISO codes, trail rewritten

```python
class CalendarEntry(base, SoftDeletable):
    """The workday (payroll) calendar from `effective_from` onward, until the
    next entry. `code` is an ISO 3166-2 code (`DE-BY`) or a country (`DE`)."""
    __tablename__ = "calendar_entries"
    id; effective_from: Date not null; code: String not null
    __table_args__ = (_live_unique("uq_calendar_entry_effective_from", "effective_from"),)
```

Upgrade, in order:

1. Drop index `uq_state_entry_effective_from`.
2. Rename table `state_entries` → `calendar_entries` and column `state` →
   `code` (native `ALTER TABLE … RENAME`, not batch mode: batch mode rebuilds
   the table from reflection and is not relied on to keep `sqlite_where`).
3. `UPDATE calendar_entries SET code = 'DE-' || code` — every row, live and
   soft-deleted, so an undo or redo that restores one restores a valid code.
4. Create `uq_calendar_entry_effective_from` (partial, `deleted_at IS NULL`).
5. The trail, as `value_codec.py`'s rule requires for a renamed column:
   - `UPDATE operations SET entity_type = 'calendar_entries' WHERE entity_type = 'state_entries'`;
   - `UPDATE operations SET field = 'code', state = 'DE-' || state, after_state = 'DE-' || after_state
      WHERE entity_type = 'calendar_entries' AND field = 'state'` (NULL stays NULL).

Labels (`operation_groups.label`) are not rewritten; they are never parsed
(UD §4.1) and say what was typed then.

- **Lossless.** Every stored code was one of the 16 validated Länder, so each
  maps to exactly one ISO code. The spec's destructive latitude is not used for
  calendar rows.
- **The rename is confirmed by the user** (§15 item 12).
- **Why rename at all** (§14, alternative 7): the column will hold `DE` or a
  foreign code, and the spec changes the group's meaning from residence to
  payroll; `StateEntry.state = "DE"` would mislead every later reader. Beta is
  the cheapest moment, and the trail rewrite the rename needs is a known
  recipe.
- **Downgrade** refuses (`_refuse_if_unrepresentable`) unless every value in
  `calendar_entries.code` and in the trail's `code` values is `DE-` plus one
  of the 16 Länder (the migration's own literal tuple); a `DE` or a foreign
  code has no place in the old schema. Otherwise it reverses steps 5 to 1.

### 6.2 185: `payday_entries`

```python
class PaydayEntry(base, SoftDeletable):
    """The rule payday follows from `effective_from` onward, until the next
    entry. `rule` is canonical recurrence text; `employer` is only a label."""
    __tablename__ = "payday_entries"
    id; effective_from: Date not null; rule: String not null; employer: String null
    __table_args__ = (_live_unique("uq_payday_entry_effective_from", "effective_from"),)
```

- Shaped like the calendar table: `START` is `date.min` (CS §2.3), one live row
  per from-date, no end entry ("There is no `end`").
- `rule` holds `render_recurrence` output, the user syntax, so later kinds need
  no migration.
- Downgrade refuses when the table holds any row, live or not (the
  `cap_entries` precedent: "the previous schema has nowhere to hold them"),
  then drops it.

### 6.3 186: the `salary:` rule becomes the first payday entry

**Decided by the user:** on an existing ledger, the stored `salary:` rule is
converted into the first payday entry at `start`, not dropped. It is dropped
only when it cannot be read as a payday rule. A new ledger gets no payday
entry: `init` seeds none. This supersedes issue 186's "the migration drops
stored `salary:` entries"; the issue's other criteria stand.

Upgrade, in order:

1. **Convert,** unless the ledger is new (below). Read the current list (the
   live row with the highest id).
   Split it on `;`, skip blank items, and take each item's role as the text
   before the first `:`, stripped. When exactly one item has role `salary`,
   its rule text parses with `parse_recurrence`, and `payday_entries` holds no
   live `start` row, insert `(effective_from = '0001-01-01', rule =
   render_recurrence(parsed), employer = NULL)`.
2. **Strip.** For **every** row of `sampling_rule_lists`, live or
   soft-deleted: drop blank items and `salary` items and rejoin with `"; "`. A
   list left empty becomes `mid-month: day 15` (a literal in the migration).

When the rule cannot be read as a payday rule, it is dropped and no entry is
made:

- **The text does not parse.** Only a hand-edited ledger can hold that: the
  setter and the 064 seed store parsed, canonical text, the vocabulary only
  grows, and payday accepts every kind.
- **Two or more `salary:` items** (two employers, a non-goal). One payday
  entry cannot hold them, and picking one would be a guess.

In both cases, and when the list had no `salary:` item, the ledger has no
`start` payday, and `report net-worth-history` shows `mid-month` rows plus the
note naming `kohle-cli payday set --from start` (§9).

- **A `start` payday set under 185 wins.** The `salary:` item is dropped and
  no second entry is made; the partial unique index would refuse one anyway.
  A history with dated entries only gets the `start` entry beside them.
- **The migration imports `parse_recurrence` and `render_recurrence`,**
  inside `upgrade()`. This is a deliberate exception to "migrations import no
  kohle code" (CS §14). "Can be read as a payday rule" means "the payday parser
  accepts it", and a frozen copy of the grammar in the migration would be a
  second grammar that can disagree with the first. The cost: this script
  depends on those two functions keeping their shape. The §13 186 M tests
  run the conversion on every test run, so a break shows at once.
- **No operation group.** The entry is written by the migration, as the
  `state`-setting conversion and the default-list seed were. `history` shows
  nothing for it, and it cannot be undone. `payday set --from start …`
  replaces it as one `update` group, whose undo brings the converted rule
  back.
- **A new ledger gets no payday entry** (decided by the user). `init` builds
  the file by upgrading an empty database through every revision, so the
  064 seed (`…; salary: last workday`) reaches this migration as if a user
  had stored it. The builder therefore tells the migration: `build_ledger`
  passes `new_ledger = not copy_existing` to `_upgrade_to_head`, which sets
  `config.attributes["new_ledger"]` beside the `connection` it already
  passes, and 186 skips step 1 when
  `context.config.attributes.get("new_ledger", False)` is true. Step 2 still
  runs, so a new ledger holds the list `mid-month: day 15` and no payday:
  `report net-worth-history` shows `mid-month` rows plus the note, and a
  `payday` cap refuses naming `kohle-cli payday set --from start` (§9). This
  is the spec's open-question default. `migrate`, and a plain
  `command.upgrade` without the attribute, take the existing-ledger path.
- **Rejected ways to tell a new ledger:** editing the 064 seed to drop its
  `salary:` item (an old migration must not change, and fresh builds at
  064 to 185 would lose their salary rows); guessing from the data ("no
  operation groups", "no accounts"), which needs a table list that drifts
  with the schema and guesses what the builder already knows; `init`
  deleting the converted row after the upgrade (a seed and its undoing in
  two places, for one decision).
- **Every row is stripped, not only the newest,** because undo and redo can
  make an older row current again (soft-deleting the newest), and every row
  must then parse under the 186 parser. The invariant is plain: no stored list
  mentions `salary`.
- **Rows stay canonical:** only the setter and the seed write them, both
  canonical, and removing whole items keeps that.
- **A salary-only list** (`salary: workday 25`) becomes the payday
  `workday 25` and the list `mid-month: day 15`, which adds `mid-month` rows
  the ledger did not have. The parser refuses an empty list, so no smaller
  change exists.
- `tests/conftest.py` mirrors a new ledger at head: the
  `_seed_default_sampling_rules` literal becomes `mid-month: day 15`, and
  nothing seeds `payday_entries`. A test that expects salary rows records a
  payday first.

**Downgrade** (to 185, where the salary rows come from the list and
`payday_entries` exists):

- When a live `start` payday entry exists, append `; salary: <its rule>` to
  the current list, so 185's salary rows follow the payday rule in force from
  the start.
- The payday entries stay in `payday_entries`, the converted one included:
  185's schema holds them. A re-upgrade finds the live `start` entry and does
  not convert again, so upgrade, downgrade, upgrade is stable.
- Nothing refuses, because the 185 schema can hold every row. Not restored,
  and said in the module docstring: the `salary:` items stripped from older
  rows; dated payday entries' rules (185's list is undated, so its salary rows
  follow the `start` rule only); a salary-only list's exact text (it comes
  back as `mid-month: day 15; salary: …`); and a new ledger's seeded
  `salary: last workday` (with no payday entry nothing is appended, so it
  comes back as `mid-month: day 15` alone).

### 6.4 187: none

`cap_entries.rule` is a free `String`, and `ck_cap_entry_end_is_both_null` is
unaffected by `payday`. An older kohle at the same revision would refuse a
`payday` cap as an invalid rule, which is how `every` and `yearly` were added
too (CS §13, kinds need no migration).

---

## 7. Decision 6: the payday history, its writes and undo (185)

### 7.1 Pure functions (`kohle/use_cases/payday.py`)

```python
@dataclass(frozen=True, slots=True)
class PaydayChange:
    effective_from: date
    rule: Recurrence

def payday_history(entries: Sequence[PaydayEntry]) -> Result[list[PaydayChange], NoStartPayday | InvalidRecurrence]
    # entries oldest first; Err(NoStartPayday) unless the first is START; each rule parsed

def paydays(history: Sequence[PaydayChange], calendar_on, start: date, end: date) -> list[date]
    # for entry i, occurrences(rule_i, max(start, D_i), min(end, D_{i+1} - 1), calendar_on); concatenated

def next_payday(history: Sequence[PaydayChange], after: date, calendar_on) -> date
    # the first payday strictly after `after`, across entries
```

- **The spec's definition, literally:** an entry's paydays are the dates its
  rule lands on in `[D_i, D_{i+1} − 1]`. A date its rule lands on after a shift
  counts where it lands: May's `workday 1` from a new entry on 2027-05-01
  shifts to 30 April, outside that entry's span, so it is not that entry's
  payday. The previous entry's April payday is computed by its own rule.
- **The calendar in force on the unshifted date** comes for free from
  `occurrences`, which already asks `calendar_on(unshifted)`.
- **Spans are clamped by the query's `start`,** so `occurrences` is never asked
  to walk from `date.min` (year 1) for the `start` entry.
- `next_payday`: from the entry in force on `after + 1`, take
  `next_occurrence(rule_i, max(after, D_i − 1))` and keep it if it is at most
  `D_{i+1} − 1`; otherwise go to the next entry. The last entry is open-ended,
  so the loop ends. `D_i − 1` is only computed for dated entries.
- **Spec example (pinned in a test):** `last workday` from `start`, `last thu`
  from 2027-02-01, calendar `DE-BY` → 2027-01-29 and 2027-02-25.
- `PaydayChange` mirrors BG's `CapChange`: the rule is parsed once, and the
  pure functions need no ORM row.

### 7.2 Writes

```python
class SetPayday(UnitOfWork[PaydayEntry, PaydayWriteError]):
    def execute(self, effective_from: date, rule: str, employer: str | None) -> Result[PaydayEntry, PaydayWriteError]
class ListPaydays(UnitOfWork[list[PaydayEntry], PaydayError]):
    def execute(self) -> Result[list[PaydayEntry], PaydayError]
```

- The rule is parsed with `parse_recurrence` before the transaction; the
  canonical text is stored. Every kind is accepted (one vocabulary); `payday`
  itself is not a kind and gets the "one of" error.
- `put_payday_entry_service(ctx, effective_from, rule, employer)` is
  `put_state_entry_service`'s shape: create; or update when either column
  differs; or nothing when both are equal, so a replay leaves no group.
- **"Setting an entry on an existing from-date replaces it"** means both
  columns are set as given: an omitted `--employer` clears a stored one
  (§15 item 8).
- The employer is free text stored as typed; omitted is NULL and lists as `-`.
- No calendar is needed to write, and a dated entry is accepted without a
  `start` entry (CS §14 rejected making command order matter).

### 7.3 Labels and undo/redo

| Write | Label | Operations |
|---|---|---|
| new from-date | `payday set start last workday` | `payday_entries N created` |
| replace | `payday set 2027-02-01 last thu --employer Acme GmbH` | one `update` per changed column (`rule`, `employer`) |
| identical | none | none |

- The label is the command path with the canonical rule, as UD §4.1 and
  `workday-calendar set` do; ` --employer <name>` is appended only when given.
- **Undo and redo need nothing new.** `PaydayEntry` is a mapped
  `SoftDeletable`, so `model_for_table` finds it; a `create` reverts to a soft
  delete, an update run reverts in one write (UD §6.3); `unique_conflicts_service`
  walks `uq_payday_entry_effective_from`, so redoing a create whose from-date
  now has another live row is refused naming its writer (UD §7.4); a later
  replace of the same row blocks undo of the earlier write (UD §7.1). Nothing
  references the table, so (b) never fires.
- **Nothing derived is stored,** so an undo re-dates every payday cap period
  and salary sample on the next read with no invalidation step.
- Pre-sweep groups stay undoable after the migrations: 184 rewrote the trail
  with the rows (§6.1), and 186 left every reachable list parseable (§6.3).

### 7.4 CLI

| Command | Arguments | `writes` | Output |
|---|---|---|---|
| `payday set` | `--from start\|YYYY-MM-DD` (required, `EFFECTIVE_FROM`), `RULE`, `--employer NAME` | `True` | `Set payday from start: last workday` (`, employer Acme GmbH` when given) |
| `payday list` | | `False` | tabulate `from`, `rule`, `employer`, oldest first, `start` for `START`, `-` for no employer; empty: ``No payday recorded; run `kohle-cli payday set --from start "<rule>"` `` |

Group help: "Payday: the dated rule your pay follows." A new group is a new
concept (command-names.md), and `docs/reference.md` picks it up through
mkdocs-click.

---

## 8. Decision 7: `payday` as a cap rule (187)

```python
# payday.py
@dataclass(frozen=True, slots=True)
class PaydayRule:            # the cap rule text `payday`
    pass

# budgeting.py
CapRule = Recurrence | PaydayRule
def parse_cap_rule(text: str) -> Result[CapRule, InvalidRecurrence]
def render_cap_rule(rule: CapRule) -> str

@dataclass(frozen=True, slots=True)
class Cap:
    amount: Decimal
    rule: CapRule            # was `recurrence`

def cap_periods(history, paydays: Sequence[PaydayChange], calendar_on, through) -> list[Period]
```

- **`payday` is not a recurrence kind.** `recurrence.py` is pure and knows no
  stored history (CS §7.1); and as a kind, the sampling list and the payday
  rule itself would accept it. It is a cap rule only.
- `parse_cap_rule`: `text.split() == ["payday"]` gives `PaydayRule()`;
  otherwise `parse_recurrence(text, kinds=(*KINDS, "payday"))`. The new
  `kinds` parameter of `parse_recurrence` only changes the "one of" list, so a
  bad cap rule names `payday` among the choices and a bad sampling rule does
  not.
- `cap_periods` asks one helper for both boundaries it needs:
  `_next(rule, after)` is `next_payday(paydays, after, calendar_on)` for
  `PaydayRule`, else `next_occurrence`. `natural_end` and
  `starts_on_occurrence` use it unchanged otherwise.
- **"A payday-history change does not cut a period by itself"** holds by
  construction: only cap entries cut (BG §4.1); a payday change only moves
  what `next_payday` returns.
- **Short:** a `payday` cap entry dated off a payday starts with a short
  period, as for any rule.
- The identical-entry collapse compares `Cap`s; `PaydayRule() == PaydayRule()`.
- `SetCap` parses with `parse_cap_rule`; `spending-cap list` shows `payday`.
  `spending-cap set … payday` never checks the payday history (BG §4.5:
  order of commands must not matter).
- **The TUI** shows no cap rule text anywhere today (the budget view shows
  periods), so 187's TUI criterion needs no change (§15 item 5).

---

## 9. Decision 8: missing histories

| Read | No `start` calendar entry, or an unresolvable stored code | No `start` payday entry |
|---|---|---|
| `report net-worth-history` | Refuses, always (unchanged, CS §9.4) | `mid-month` rows only, and a note after the table |
| `report budget` | Refuses only when an evaluated rule shifts | Refuses only when a cap entry has rule `payday` |
| `payday list`, `workday-calendar list` | — | — |
| `payday set`, `spending-cap set`, `workday-calendar set --from D` | never checks | never checks |

- **Evaluated rules in `QueryBudget`:** every cap entry's recurrence, plus
  every payday entry's rule when any cap entry is `payday`. Order of checks:
  parse cap entries; if a `payday` cap exists and the payday history has no
  `start` entry, `NoStartPayday`; then, if any evaluated rule shifts and the
  calendar lookup failed, its error. Payday comes first because the payday
  rules decide whether a calendar is needed at all.
- **Messages:**
  - `NoStartCalendar`: ``no workday calendar from the start of the ledger; record it with `kohle-cli workday-calendar set --from start <code>` ``
  - `NoStartPayday`: ``no payday from the start of the ledger; record it with `kohle-cli payday set --from start "<rule>"` ``
  - history note: ``No salary rows: no payday is recorded from the start; add one with `kohle-cli payday set --from start "<rule>"` ``
- **The history's note is data, not an error.** `NetWorthHistory` returns
  `HistoryReport(rows: list[HistoryRow], payday_missing: bool)`. It turns
  `NoStartPayday` into `payday_missing = True` and an empty payday history;
  `InvalidRecurrence` from a hand-edited row still propagates. The CLI prints
  the note; the TUI reads `.rows` and shows no note (TUI changes are a
  non-goal). With `--role salary` and no payday, the `--to` row and the note
  remain.
- **A dated-only payday history counts as missing,** as a dated-only calendar
  history does (CS §9.4): before its first date nothing defines payday.
- **Spec conflict:** the Technical Approach says a `salary` sample refuses;
  the Open Questions default and issue 186 say rows plus a note. This design
  follows the issue (§15 item 1).

---

## 10. The `salary` sample from the payday history (186)

- `parse_sampling_rules` refuses role `salary` with `SalaryIsPayday(item)`:
  ``the salary rows are taken on each payday, not from the sampling list; set payday with `kohle-cli payday set --from <start|YYYY-MM-DD> "<rule>"` ``.
  `InvalidRole` now lists `roles: mid-month`, and `EmptySamplingRules` says
  `with role mid-month`.
- `Role` keeps `mid_month` and `salary`: `--role`, the `role` column and the
  TUI cycle (`_ROLES = (None, *Role)`) are unchanged.
- `sample_dates(rules, paydays: Sequence[PaydayChange], calendar_on, start, end)`:
  rule dates get `mid-month`, `paydays(...)` dates get `salary`, merged by
  date as today. It stays total, and stays the one function a backfill calls.
- The sample is the balance at the end of the payday, as today; nothing in
  the valuation changes.
- **Equivalence guard:** `mid-month: day 15` plus a `start` payday
  `last workday` must give exactly `sample_dates_last_working_day_by.txt`
  (unedited), and the CLI run in `test_pre_feature_equivalence.py`, with a
  `payday set --from start "last workday"` added to its setup, must still
  match `net_worth_history_pre_sampling.txt` (unedited).

---

## 11. Errors (`kohle/domain/domain_errors.py`)

| Class | Replaces | Slice |
|---|---|---|
| `CalendarError(Exception)` (base, wraps infrastructure) | `StateError` | 184 |
| `NoStartCalendar(CalendarError)` | `NoStartState` | 184 |
| `UnknownCalendarCode(CalendarError)` `value, accepted` | `InvalidState` | 183 (lookup), 184 (setter) |
| `UnqualifiedCalendarCode(CalendarError)` `value, qualified` | — | 184 |
| `StartCalendarDiffers(CalendarError)` | `StartStateDiffers` | 184 |
| `PaydayError(Exception)` (base, wraps infrastructure) | — | 185 |
| `NoStartPayday(PaydayError)` | — | 185 |
| `SalaryIsPayday(SamplingError)` `item` | — | 186 |

In 183 `UnknownCalendarCode` subclasses `StateError`, and `NoStartState` stays;
184 renames the base. Unions after the sweep:

- `PaydayWriteError = PaydayError | InvalidRecurrence`
- `HistoryError = ValuationError | SamplingRulesError | CalendarError | PaydayError`
- `BudgetError = CapError | AccountError | JournalError | InvalidRecurrence | CalendarError | PaydayError | LotError`
- `InitError = LedgerError | SettingError | CalendarError`

---

## 12. The decision categories

### State and data lifecycle

- **`payday set`, `workday-calendar set`:** validated before the transaction;
  one `INSERT`, or one write of the changed columns, or nothing; one
  `OperationGroup` or none. A replace overwrites the previous values of that
  from-date; the trail keeps them as before-values, which is what undo uses.
- **Reversible and audited:** both tables are soft-deletable with live-unique
  keys, so every write is undoable and redoable by the generic revert (§7.3).
- **Nothing derived is stored.** Paydays, cap periods and samples are
  recomputed per read from the histories, so a change or an undo re-dates
  everything at once, "changing the payday rule once re-dates every `payday`
  cap" included.
- **Migrations** run inside `migrate`'s all-or-nothing staging, one per
  schema-bearing slice so each downgrade is testable alone. 184 is lossless
  and reversible for German codes. 185 is reversible while empty. 186
  converts an existing ledger's `salary:` rule into the `start` payday entry
  (a new ledger gets none) and strips the lists; its downgrade puts the `start` payday rule back into the current
  list, losing only what §6.3 lists. None of them writes an
  `OperationGroup`, as the state-setting conversion and the default-list
  seed did not.
- **The trail stays consistent with the rows** across 184 (rewritten) and 186
  (every row parseable), so no pre-sweep group becomes un-revertible.
- **Process-global caches:** `_public_holidays` (as today, now in the plugin
  module) and the TUI's `KohleApp.calendars`, both read-only after build.

### Error propagation

- **`Calendar.is_closed`** returns a bool and has no error path; a plugin bug
  propagates as an exception and is caught only by `DbTransaction.execute`'s
  broad catch (the AGENTS.md override), like any other.
- **`plugin_manager`** raises `TypeError`/`ValueError` for a malformed entry
  point, as today, at the app layer.
- **`workday_calendar.py`** returns `UnknownCalendarCode`,
  `UnqualifiedCalendarCode`, `NoStartCalendar`; **`payday.py`** returns
  `NoStartPayday` and passes `InvalidRecurrence` through (it already names the
  bad text). **Services** wrap infrastructure failures as
  `CalendarError(str)` / `PaydayError(str)`.
- **The one change of representation:** `NetWorthHistory` turns
  `NoStartPayday` into `HistoryReport.payday_missing`. Everywhere else errors
  pass up unchanged and the CLI turns them into `ClickException`.
- **What each layer knows:** `recurrence.py` knows `Calendar` only;
  `workday_calendar.py` knows codes and the plugin mapping, not `holidays`;
  the German plugin knows `holidays` and Germany; `payday.py` knows `START`
  and recurrence, not where calendars come from; only the CLI renders `start`,
  `-` and the note.

### Concurrency and ownership

- **Single-threaded.** Every `kohle-cli` process is one thread, and the TUI
  runs its reads on Textual's main thread (no workers exist). Stated, not
  assumed: `_public_holidays`' `HolidayBase` values fill years lazily on
  lookup, which is safe only single-threaded; a later TUI worker must lock
  around report calls or keep them on one thread (CS §13's note, unchanged).
- **Plugins are stateless** by contract; one instance per process (CLI per
  command, TUI per app).
- **Concurrent writers** are serialised by SQLite. Two `payday set` for one
  new from-date: the second fails on `uq_payday_entry_effective_from` and is a
  `PaydayError` with nothing written.
- **Reads are not one snapshot** (CS §13): a `payday set` committing mid-report
  can mix before and after in that run; a re-run is consistent.

### Reuse

Used, not reimplemented:

- `plugin_manager._load` and the `kohle.plugins` group (PF); the PF test
  pattern of patched entry points for a third plugin;
- `put_state_entry_service`'s create/update/no-op shape for payday;
  `_live_unique`; `SoftDeletable`; `crud_*`; `UnitOfWork`;
- `EFFECTIVE_FROM` and `parse_effective_from` for `payday set --from`;
- `occurrences` and `next_occurrence` for paydays; BG §4.5's refusal gate,
  extended rather than duplicated; `cap_periods`' tiling, with one boundary
  helper;
- the generic revert and its refusals (UD §6, §7); `_refuse_if_unrepresentable`;
  `value_codec`'s trail-rewrite rule;
- the oracle fixtures as the regression guard for every slice.

Introduced for the next piece of work:

- `Calendar` is what the exchange-calendar brief implements over
  `holidays.financial_holidays`.
- `paydays()` is what "payday months in other reports" (a non-goal here)
  would call.
- `load_calendar_plugins` and the calendar section of `writing-plugins.md`.

Considered and not factored: a generic `put_dated_entry_service` over
`state`/`cap`/`payday`. It would take the model, the key columns, the value
columns and the error factory to save about twenty lines; the three error
types differ per module. Copying the shape matches what `cap_services.py` did.

### Extension points

- **Calendar plugins.** Contract: `CalendarPlugin` and `Calendar` (§2.1,
  §2.2); keyed by country; codes are `<name>` and `<name>-<subdivision>`; no
  I/O or heavy imports at import, construction or `calendar()`; an open day in
  any seven; stateless. A new country is a new package with one entry point
  and no change to kohle.
- **Exchange calendars (later):** implement `Calendar`; how a unit names its
  exchange is that brief's decision.
- **Recurrence kinds:** CS §13's contract, now with `LastWeekday`.
- **Cap rules:** `CapRule` is closed; `payday` is its one named member. No
  hook for more.
- **Payday:** none. One employer at a time, no end, no gaps (non-goals).

### Build vs. buy

| Component | Decision | Evaluated, and what it could not do |
|---|---|---|
| Holiday data | **Buy:** `holidays` 0.106, already pinned | — |
| Calendar interface | **Build** (one ABC, one method) | `holidays.HolidayBase` as the interface: ties `recurrence.py` to the package, which the spec forbids, and `country_holidays("DE")` lacks the 24/31 closing. `workalendar`: not a dependency, and its calendars mix holiday data with business-day arithmetic kohle already has. `exchange_calendars` / `pandas_market_calendars`: exchanges only, a heavy dependency for a later brief that `holidays.financial_holidays` already serves. |
| Plugin discovery | **Buy:** `importlib.metadata` via the existing `plugin_manager` | — |
| `last <weekday>` | **Build** | `dateutil.rrule(BYDAY=TH(-1))`: CS §3.2 and BG §2.1 rejected RRULE (no shift, no rendering, clamping). |
| Payday history | **Build:** a dated table like `state_entries` | `settings` or the sampling list: undated or a key/value channel (CS §2.1). |

### Abstractions introduced

| Abstraction | Forcing problem |
|---|---|
| `Calendar` | Recurrence must ask "closed?" without naming a country or a package; exchanges must fit later. |
| `CalendarPlugin` | A code must find its calendar through entry points, and refusals must list the accepted codes. |
| `GermanCalendarPlugin`, `_GermanCalendar` | The only implementation; holds the holidays call and the 24/31 rule. |
| `load_calendar_plugins` | The third kind's loader beside the other two. |
| `calendar_lookup` | Replaces `state_lookup`, same shape: one refusal, one closure. |
| `LastWeekday` | A kind with its own rendering and unshifted date. |
| `CalendarEntry`, `PaydayEntry`, their service modules | Storage. |
| `PaydayChange`, `payday_history` | Rules parsed once; pure functions free of ORM rows (BG's `CapChange`). |
| `paydays`, `next_payday` | The spec's definition across entries; caps need "the next one after". |
| `PaydayRule`, `CapRule`, `parse_cap_rule` | A cap rule that is not a recurrence. |
| `kinds` parameter of `parse_recurrence` | Cap errors must list `payday`; sampling errors must not. |
| `HistoryReport` | The note needs a flag the rows cannot carry. |
| `SetPayday`, `ListPaydays`, `SetWorkdayCalendar`, `ListWorkdayCalendar` | One use case per command. |
| The errors in §11 | Each is a distinct user message. |

Deliberately not introduced: a `CalendarCode` class (codes stay `str`); a
calendar registry beyond the plugin mapping; a `WorkdayCalendarHistory`
wrapper; `payday` as a recurrence kind; a generic dated-entry service; a
default for `calendars=`; a guard in the shift loop.

---

## 13. Slices: files and test layers

Layers: **L1** pure, no session; **L2** use case on the `session` fixture;
**L3** CLI through `CliRunner`; **M** migration round trips on a file ledger;
**G** the permanent guards; **D** checked docs examples.

### 182: `last <weekday>`

- **Production:** `recurrence.py` only (§4).
- **L1** `test_recurrence.py`: round trip of all seven; §4's table; the
  ascending check; the error rows (`last friday`, `last`, `last 5`, `5th fri`)
  and `ALL_KINDS` updated.
- **L3** `test_sampling_cli.py`: `salary: last thu` accepted (its
  `last friday` expectation updated); `test_budgeting_cli.py`: a `last fri`
  cap and its periods.
- **D:** the rules tables in `docs/reports.md` and `docs/budgeting.md`.
- **Fixtures:** none change; the oracle covers only the old kinds.

### 183: the calendar interface and the German plugin

- **Production:** `calendar_plugin.py`; `kohle_german_calendar.py` and its
  entry point; `plugin_manager.py`; `recurrence.py`; the `calendar_on` rename
  in `sampling.py` and `budgeting.py`; `calendar_lookup` in `bundesland.py`
  (with the §2.5 shim); `calendars=` on `QueryBudget` and `NetWorthHistory`;
  the two CLI reports; `KohleApp.calendars` and the two views; the Deutsche
  Bank importer's deferred imports (§16 risk 3).
- **L1:** `test_german_calendar.py` (the moved `is_working_day` table as
  `is_closed`; `DE` national; 24/31 present under every Land; importing the
  plugin module and calling `calendar()` does not import `holidays`, in a
  subprocess); `test_calendar_plugin_contract.py` (kind partition across three
  kinds, duplicate `DE` refused, neither-kind `TypeError`); a stub calendar
  closed on Mondays drives `occurrences` to show recurrence asks only
  `is_closed`; `calendar_lookup` (start, move, future, no start, missing
  plugin).
- **L2/L3:** existing suites with only the §3.2 plumbing changes.
- **G:** `test_price_guards.py`'s transitive check unchanged and passing.
- **Gate:** §3.2's list passes unedited.

### 184: ISO codes, the rename and the migration

- **Production:** `workday_calendar.py` (replacing `bundesland.py`),
  `calendar_services.py` (replacing `state_services.py`), `CalendarEntry`, the
  184 migration and `HEAD_REVISION`, §11's renames, `ledger.py` (§5.3), the CLI
  wording (§5.2), `init` loading plugins; docs: `docs/reports.md` ("Bundesland
  history" becomes "Workday calendar", and `budgeting.md`'s link to
  `#bundesland-history` follows), `docs/budgeting.md`, `docs/getting-started.md`,
  `docs/index.md`, `docs/plugins.md` and its hook (a `calendar` kind),
  `docs/writing-plugins.md` (three kinds; a calendar section rendering both
  ABCs; "defer heavy imports"), `dev/docs/command-names.md`, `AGENTS.md`
  (§13.1), `dev/beta-sandbox.sh`, `docs/demo/taste.tape`.
- **L1** `test_workday_calendar.py`: §5.1 for `DE`, `DE-BY`, `BY` (hint),
  `DE-XX`, `FR`, `FR-75`, `de-by`, `""`, `1`, and with no plugin installed;
  `calendar_lookup` refusing a stored `FR-75` with no French plugin.
- **L2:** set/list, replace, no-op; undo and redo of a calendar write.
- **L3:** messages; `init` with `workday-calendar = "DE-BW"`, with `state`
  (unknown key), with `"BW"` (hint), and the existing-ledger comparison; the
  move abroad with a stub `FR` plugin installed through patched entry points:
  2027 paydays follow its calendar, and 31 December 2027 (a Friday) is open
  under it.
- **M:** upgrade rewrites live and soft-deleted rows and the trail; an update
  group recorded before the upgrade is undone after it and restores a `DE-`
  code; the partial index exists with its `WHERE` (`sqlite_master.sql`);
  downgrade round trip; downgrade refused with a `DE` or `FR-75` code; the
  existing `test_migration_downgrade.py` tests that write `state_entries` at
  head move to `calendar_entries` with `DE-` codes.
- **G:** `test_live_rows._GHOSTS` key `calendar_entries`;
  `test_docs_plugin_list.py` (the calendar row; bundled-plugin docstrings over
  three kinds); `test_price_guards.py` gains `workday_calendar.py`;
  `test_operation_trail.SCRIPT_LABELS` codes.
- **Fixtures:** the in-place rewrite of §16 risk 1, 184 part.

### 185: the payday history and group

- **Production:** `PaydayEntry`, the 185 migration and `HEAD_REVISION`,
  `payday_services.py`, `payday.py` (without `PaydayRule`), `PaydayError`,
  `NoStartPayday`, the `payday` group; docs: `docs/budgeting.md` (the group),
  `dev/docs/command-names.md` (a `payday` row), `AGENTS.md`.
- **L1** `test_payday.py`: the spec example; span edges (§7.1's 1 May case);
  `next_payday` across a change; the calendar in force on the unshifted date
  (a `DE-BY` → `DE-BE` move around Fronleichnam 2029-05-31); every kind
  accepted, `payday` refused.
- **L2:** create, replace (employer cleared when omitted), no-op; labels;
  undo/redo of a create and of a replace; redo refused on the same key.
- **L3** `test_payday_cli.py`: set, list, empty list, `--from` usage errors
  (exit 2, no session), bad rule (exit 1, nothing written).
- **M:** round trip; downgrade refused with a row, including a soft-deleted
  one.
- **G:** `test_reader._WRITE_ARGV` += `payday set`; `test_live_rows._READ_ARGV`
  += `payday list` and `_GHOSTS` += `payday_entries`; the write guard's
  command coverage drives `payday set`; `test_command_structure` (the group in
  the reference); `test_price_guards.py` += `payday.py`, `payday_services.py`.

### 186: the `salary` sample from the payday history

- **Production:** `sampling.py` (§10), `reporting.py` (`HistoryReport`, the
  payday read), the CLI note, the TUI's `.rows`, the 186 migration (after
  185's) and `HEAD_REVISION`, `schema.py`'s `new_ledger` attribute, the
  conftest seed (§6.3); docs: `docs/reports.md` (the source of the sample;
  examples with salary rows gain a `payday set` line) and
  `docs/getting-started.md` (a new ledger has no payday).
- **L1:** the §10 equivalence against `sample_dates_last_working_day_by.txt`;
  `salary:` refused with the hint; `sample_dates` with an empty payday list.
- **L2:** no payday: `mid-month` rows and
  `payday_missing`; a dated-only history counts as missing; a payday change
  moves the salary samples.
- **L3:** the note, with and without `--role salary`; the pre-feature
  figures oracle (§10); tests that expect salary rows (sampling, history,
  TUI role cycle) record a `start` payday first.
- **M** (a file ledger upgraded to 185, rows inserted, then upgraded to 186,
  unless the bullet says `init`):
  - a ledger whose list is `mid-month: day 15; salary: workday 25` gets the
    payday entry `(start, workday 25, no employer)` and the list
    `mid-month: day 15`;
  - an unreadable rule (a hand-edited `salary: fortnightly`) is dropped: no
    payday entry, the list stripped, and `report net-worth-history` shows
    `mid-month` rows and the note;
  - two `salary:` items are both dropped, with no entry;
  - a live `start` payday set at 185 is kept, and no second entry is made;
  - a dated-only payday history gains the `start` entry;
  - a salary-only list becomes the payday entry plus `mid-month: day 15`;
  - every row is stripped, soft-deleted ones included; an old sampling group
    undone after the upgrade exposes a salary-free list;
  - a ledger fresh from `init` (through `build_ledger`) holds the list
    `mid-month: day 15` and no payday entry, and its
    `report net-worth-history` shows `mid-month` rows plus the note naming
    `kohle-cli payday set --from start`;
  - a pre-sampling ledger upgraded to head (`command.upgrade` without the
    attribute, as the existing test does) gets the list
    `mid-month: day 15` and the payday `start: last workday` (the
    `test_a_ledger_migrated_from_before_the_feature_holds_exactly_the_default_list`
    expectation becomes both);
  - the converted entry has no group; `payday set --from start "last thu"`
    replaces it as one `update` group, and undoing that restores the
    converted rule;
  - downgrade appends `salary: <start rule>` to the current list and keeps the
    payday entries; upgrade, downgrade, upgrade ends where the first upgrade
    did; a new ledger's downgrade appends nothing.
- **G:** `test_live_rows._GHOSTS["sampling_rule_lists"]` loses its `salary:`
  item; `SCRIPT_LABELS` (two sampling labels change text, one `payday set`
  label added).
- **Fixtures:** §16 risk 1, 186 part.

### 187: `payday` as a cap rule

- **Production:** `PaydayRule`, `CapRule`, `parse_cap_rule`,
  `render_cap_rule`, `Cap.rule`, `cap_periods(…, paydays, …)`, the
  `QueryBudget` gates (§9), `parse_recurrence(kinds=)`; docs:
  `docs/budgeting.md` (the rule; "`workday 25` runs from payday to payday"
  becomes the `payday` example).
- **L1:** periods across a payday change are not cut and move only the next
  boundary; short when the cap is dated off a payday; the identical-entry
  collapse with `payday`.
- **L2/L3:** one `payday set` re-dates every `payday` cap's later periods and
  leaves a `day 1` cap's identical; refusal with a `payday` cap and no `start`
  payday names `kohle-cli payday set --from start`; with payday `day 25` (no
  shift) and no calendar, a `payday` cap budget succeeds; `spending-cap set …
  payday` with no payday history succeeds, and `report budget` on a ledger
  fresh from `init` with that cap refuses naming `kohle-cli payday set --from
  start` (the M half of §6.3's new-ledger rule; it lands here because the
  `payday` cap rule does); `spending-cap list` shows `payday`;
  a bad cap rule lists `payday`, a bad sampling rule does not.
- **Fixtures:** none change (no oracle script has a `payday` cap).

### 13.1 AGENTS.md sentences (proposed)

- 184: "The workday calendar is an effective-dated history of ISO codes in
  `calendar_entries`; the country part of the code in force picks a calendar
  plugin, a third kind in `kohle.plugins`, which the app layer loads and hands
  to use cases. `kohle/use_cases/recurrence.py` asks only `Calendar.is_closed`."
- 185/186: "Payday is an effective-dated rule in `payday_entries`; the
  net-worth `salary` sample and `payday` caps follow it, and the sampling list
  holds `mid-month` rules only."

---

## 14. Alternatives rejected

1. **Use cases load the plugins themselves** (`load_calendar_plugins()` inside
   `calendar_lookup`, or a `calendars=None` default meaning "discover").
   Hidden I/O in use cases; `plugin_manager` imports `price_plugin`, which the
   price guard forbids in `recurrence.py`, `sampling.py` and `budgeting.py`;
   two paths to the same object; tests tied to installed entry points.
2. **A separate entry-point group (`kohle.calendars`).** It would avoid
   importing every importer on each report (§16 risk 3), but the spec and
   issue 183 name `kohle.plugins`.
3. **`Calendar` as `Callable[[date], bool]`.** No docstring contract for
   `writing-plugins.md`; inconsistent with the other plugin contracts.
4. **`plugin.is_closed(day, subdivision)`.** Recurrence would carry codes or
   subdivisions, and an exchange has none.
5. **Weekends decided in `recurrence.py`.** Hard-wires Saturday and Sunday,
   which exchanges and other countries do not share.
6. **The 24/31 closing in `recurrence.py` or as a shared "bank" rule.** The
   spec puts it in the German plugin, and it is not a fact about other
   countries' payrolls.
7. **Keeping `state_entries` / `state`.** Misnames a payroll calendar that may
   be `DE` or foreign; the rename's trail rewrite is a known recipe, and beta
   is the cheap moment. The user confirmed the rename.
8. **Dropping every stored `salary:` rule** (issue 186's wording, this
   design's first draft). The user chose conversion: an existing ledger keeps
   its salary rows across the upgrade with no command. Dropping remains only
   for rules that cannot be read as a payday rule. A frozen copy of the rule
   grammar inside the migration was rejected too (§6.3). A default payday on
   new ledgers was rejected by the user: `init` seeds none.
9. **Rewriting only the newest sampling row, or appending a stripped row.**
   Older rows stay reachable through undo/redo and would fail the 186 parser
   (rewrite-in-place keeps one plain invariant).
10. **`payday` as a recurrence kind.** Breaks `recurrence.py`'s purity and lets
    the sampling list and the payday rule accept it.
11. **`report net-worth-history` refusing without a payday.** Issue 186 and
    the spec's default chose rows plus a note.
12. **`--employer` kept on replace when omitted.** "Replaces it" reads as the
    whole entry.
13. **Calendar plugins passed through Click's `obj`.** `obj` is the session
    factory that almost every CLI test injects.
14. **Resolving the plugin per date, lazily.** Eager per-entry resolution makes
    the refusal deterministic; a lazy one saves nothing when payday shifts,
    the common case.
15. **A guard in the shift loop against a calendar closed every day.** A
    plugin bug, which kohle does not catch (PF); the contract states the term.
16. **Keeping the init key `state` with an ISO value.** It names the meaning
    the spec retires; both choices change the same test lines.
17. **Case-insensitive codes.** One spelling per code, as with `STATES`.
18. **A generic `holidays`-backed plugin for every country** (open question
    3). A non-goal; the default is the German plugin only.
19. **`plugin list` listing calendar plugins.** It lists the names `import`
    takes, and its output is in the oracles; the docs table lists all kinds.
20. **Making the 183 refactor and 184's codes one slice.** The issues split
    them so that the refactor's byte-identity is checkable on its own.

---

## 15. Gaps in the spec and the issues

1. **Missing payday for a `salary` sample: refuse or note?** The spec's
   Technical Approach says reads refuse for "a `payday` cap, or a `salary`
   sample"; its Open Questions default and issue 186 say `mid-month` rows plus
   a note. This design follows issue 186. The spec sentence should drop
   "or a `salary` sample".
2. **Issue 183's "the current tests pass without edits" cannot hold
   literally.** The spec replaces `state_on`; the pure tests inject a function
   returning `"BY"` and call `is_working_day` directly, and the use-case tests
   must pass the plugins. §3.2 gives the reading this design proposes: every
   fixture, baseline, docs example and expected value unchanged; only injection
   helpers, call-site arguments and tests of removed functions change.
3. **`init.toml` is not mentioned.** Its `state` key, `StartStateDiffers`,
   `getting-started.md`, the sandbox script and the demo tape all carry bare
   Bundesland codes. Proposed: key `workday-calendar` with an ISO value (§5.3).
4. **Plugin docs are not in the spec's Docs list.** A third plugin kind belongs
   on `docs/plugins.md` and `docs/writing-plugins.md`; proposed in 184.
5. **Issue 187's TUI criterion is vacuous:** the TUI shows no cap rule text
   today. Nothing changes there.
6. **The three open questions** are still listed in a frozen spec; this design
   takes each default (see the header).
7. **The oracle scripts say "do not edit without recapturing".** 184 and 186
   must rewrite them in place, as cli-command-naming did (§16 risk 1).
8. **Replace semantics for `--employer`** are not stated; this design clears
   an omitted one (§7.2).
9. **The calendar migration needs no destruction:** the rewrite is lossless.
   The destructive latitude is used only for `salary:` rules that cannot be
   read as a payday rule and for the `salary:` items of older lists.
10. **The `kohle.plugins` group makes every report import every plugin**
    (§16 risk 3); the spec's choice of group causes it.
11. **Settled by the user: 186 converts an existing ledger's `salary:`
    rule** into the `start` payday entry, and a new ledger gets none (§6.3).
    Issue 186's "the migration drops stored `salary:` entries" no longer
    describes the migration. The spec's "fresh ledger with no payday
    history" default holds as written.
12. **Settled by the user: the rename** of `state_entries.state` to
    `calendar_entries.code` is confirmed (§6.1, §14 alternative 7).

---

## 16. Risks

1. **The oracle fixtures change in place, twice.** The scripts under
   `tests/*_baseline.py` and their fixtures are rewritten in place, in the
   commit that changes the behaviour, and nothing else in them changes:
   - **184:** in `pre_feature_baseline.SCRIPT`, `BY` → `DE-BY` and `NW` →
     `DE-NW`; in `tui_wiring_baseline.TOUCHED`, `BY` → `DE-BY`. In
     `pre_feature_baseline.txt`, `undo_baseline.txt` and
     `tui_wiring_baseline.txt`: the two `$ workday-calendar set` lines and
     their confirmations, the `workday-calendar list` block, and in the TUI
     fixture the `--from yesterday` block (`… [OPTIONS] CODE`). `history`
     blocks are not compared (`oracle_blocks.without_list_operations`). No
     group id moves.
   - **186:** `["payday", "set", "--from", "start", "last workday"]` is
     inserted after `["workday-calendar", "list"]`, because the conftest
     ledger, like a new one, has no payday (§6.3); the two
     `net-worth-sampling set` lines become `mid-month: day 10` and
     `mid-month: day 15`. The three `net-worth-sampling` blocks change, a
     `payday set` block appears, and every `net-worth-history` and `budget`
     block must stay byte-identical, which is the point of the oracle. The
     insert adds one group, so the 15 `Undid group N` / `Redid group N`
     lines of `tui_wiring_baseline.txt` shift by one, and `SCRIPT_LABELS`
     gains a line. No in-place rewrite keeps the group count without
     dropping either the payday write or the sampling-list coverage.
   - Before each rewrite, grep the tests for other hard-coded group ids or
     labels derived from these scripts.
2. **Undo across the migrations.** If 184's trail rewrite misses
   `entity_type`, `field` or a value, undoing an old calendar group fails in
   `model_for_table('state_entries')` or writes a bare code. §13 184's M tests
   pin it.
3. **Every report now imports every plugin.** Loading all `kohle.plugins`
   entry points imports pandas through the Deutsche Bank importer: measured
   ~0.5 s on top of the CLI's ~0.67 s import, for `report budget`,
   `report net-worth-history`, `workday-calendar set` and `init`. 183 moves that
   importer's `pandas`, `numpy`, `statemachine` and `pyparsing` imports into
   its import method (string annotations where they name pandas types), and
   `writing-plugins.md` asks plugins to defer heavy imports. Without that, the
   reports are about 70% slower to start.
4. **A broken third-party entry point now breaks reports,** not only `import`
   and `price fetch`, because `_load` imports every entry point.
5. **A stale install lacks the new entry point,** so every calendar read
   refuses with `UnknownCalendarCode`. `uv run` re-syncs when `pyproject.toml`
   changes; a manual environment needs `uv sync`.
6. **SQLite rename and the partial index.** Batch mode could rebuild the table
   without `sqlite_where`; 184 uses native renames and recreates the index, and
   a test reads `sqlite_master`.
7. **`occurrences` from `date.min`.** Any caller that passes a span starting at
   `START` would walk from year 1 and ask `holidays` for it. `paydays()` clamps
   by the query start; `next_payday` starts at `after + 1`.
8. **`test_migration_downgrade.py` writes `state_entries` at head** in several
   tests; they move to `calendar_entries` in 184 and then exercise 184's
   downgrade on the way to `BEFORE_STATE_ENTRIES`.
9. **The 183 shim** (`f"DE-{state}"`) must leave with 184; a test in 184 that
   stores `DE` alone fails if it stays.
10. **A plugin whose calendar closes every day hangs** the shift loop
    (contract, §2.1). Tests run under `pytest-timeout`.
11. **Docs anchors:** renaming the "Bundesland history" heading breaks
    `budgeting.md`'s link; `mkdocs build --strict` catches it.
12. **The demo GIF** (`docs/demo/taste.gif`) records `taste.tape`'s
    `init.toml` line; it shows the old `state = "BW"` until it is re-recorded.
13. **Holiday data drift** is unchanged: the pin on `holidays` 0.106 stays,
    and a deliberate upgrade can move a date (the `reports.md` sentence stays).
14. **The 186 migration depends on app code** (`parse_recurrence`,
    `render_recurrence`). A later change to their shape breaks this old
    script for ledgers still at 185. The 186 M tests run the conversion on
    every test run, so the break is caught when it is made.
15. **The converted payday entry has no group.** `history` does not say
    where it came from, and it cannot be undone, only replaced. `payday list`
    shows it like any other entry.
16. **A new ledger has no salary rows and refuses `payday` caps** until
    `kohle-cli payday set --from start` is run, where a new ledger before the
    sweep sampled `last workday` by default. The note and the refusal name
    the command; `docs/getting-started.md` says so. Tests and docs examples
    that relied on the default salary rows must record a payday first; a
    missed one shows as a changed expected output, not a silent pass.
17. **A salary-only list gains `mid-month` rows,** and **the 186 downgrade is
    not an exact round trip** for that list, for dated payday entries, for
    older rows and for a new ledger's seeded salary item (§6.3).
18. **The `new_ledger` attribute is the only thing between a new ledger and
    a converted `last workday` payday.** A future builder that upgrades an
    empty file without setting it gets the existing-ledger path. The 186 M
    test on a ledger built by `init` pins it.
