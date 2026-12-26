# [feat] The `salary` sample comes from the payday history

`report net-worth-history` takes its `salary` sample on each payday, and the sampling list is reduced to `mid-month`. Spec: `dev/specs/recurrence-sweep.md`. Depends on 185.

## Acceptance Criteria

- The `salary` sample is taken on each payday with the salary in (the balance at the end of that day, as today).
- The sampling list keeps only `mid-month` and stays undated; the migration turns the current list's single `salary:` rule into the payday entry at `start`, and drops it (with no entry) when it doesn't parse, when the list has two or more `salary:` items, or when a `start` payday already exists. A fresh ledger has no payday entry.
- `net-worth-sampling set` refuses a `salary:` entry with a hint naming `kohle-cli payday set`.
- With no payday entry at `start`, the report shows `mid-month` rows only and says how to add salary rows, instead of refusing.
- The TUI's role cycle (all / `mid-month` / `salary`) is unchanged.
- `docs/reports.md` describes the new source of the sample.
