# [feat] `payday` as a cap rule

A cap may name `payday` as its rule, so changing employer is one dated entry for every such cap. Spec: `dev/specs/recurrence-sweep.md`. Depends on 185.

## Acceptance Criteria

- A cap's periods under `payday` run from one payday to the day before the next, across payday-history changes.
- A payday-history change does not cut a period by itself; it only moves the next payday.
- Changing the payday rule once re-dates every `payday` cap's later periods and leaves a `day 1` cap unchanged.
- Explicit rules (`day 1`, `workday 25`, `every 3 months from …`) stay valid.
- A `payday` cap with no payday entry at `start` is refused, naming `kohle-cli payday set --from start`.
- The TUI shows `payday` as the cap's rule text; nothing else changes there.
- `docs/budgeting.md` describes the rule.
