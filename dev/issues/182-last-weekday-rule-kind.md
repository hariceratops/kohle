# [feat] The `last <weekday>` rule kind

`last mon` to `last sun` mean the last such weekday of the month, accepted by every parser that takes a rule. Spec: `dev/specs/recurrence-sweep.md`. Depends on none.

## Acceptance Criteria

- Payday (once it exists), caps and sampling accept `last mon` … `last sun`.
- `last thu` in October 2026 (five Thursdays) lands on the 29th, where `4th thu` lands on the 22nd.
- It shifts back to a working day, as `<nth> <weekday>` does.
- A bad weekday is refused, and the old hint that rejects `last thu` in favour of an ordinal is gone.
- `docs/budgeting.md` and `docs/reports.md` list the new kind.
