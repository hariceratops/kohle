# [feat] The `salary` sample from the derived paydays

`report net-worth-history` takes its `salary` sample on the derived paydays. Spec: `dev/specs/observed-paydays.md`. Depends on 188.

## Acceptance Criteria

- The `salary` sample is taken, with the salary in, on each observed payday, and on rule dates only where no credit applies.
- No sample is taken on a forecast date, including one that has passed with no credit seen.
- An entry without an account behaves as today, so a ledger with rule-only paydays gives the same samples as before.
- `docs/reports.md` describes the source of the sample.
