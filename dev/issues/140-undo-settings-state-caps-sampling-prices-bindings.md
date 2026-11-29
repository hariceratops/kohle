# [feat] Undo created rows for settings, state, caps, sampling rules, prices and price bindings

`prices`, `price_bindings`, `settings`, `sampling_rule_lists`, `state_entries` and `cap_entries` gain `deleted_at`; every read of them, and every uniqueness check on them, considers live rows only. Depends on 139.

## Acceptance Criteria

- A migration adds `deleted_at` to the six tables; uniqueness on them (e.g. `prices(unit, date)`, `state_entries.effective_from`) applies to live rows only.
- Undo works for `fetch-prices`, `set-price-source`, `move-state`, `set-cap`, `end-cap`, `set-sampling-rules` and `set-setting`; reports read as if the group never ran.
- After undoing a fetch, fetching the same close works again; after undoing a state entry, setting the same state date works again.
- The live-row filter (design §5.2) covers every table with `deleted_at` inside `ctx.run`, including those that already had it; later slices only extend the read guard.
- Accounts, units and split groups get partial unique indexes over live rows (migration b).
- Refusal (d): a redo that would clash with a live unique key (undo `add-account X`, add X again, redo) is refused, names the blocking group, and writes nothing.
- A guard test fails any read of these tables that returns a soft-deleted row.
- The affected guide pages describe undo where it replaces the old workaround (e.g. re-setting a wrong-date state or cap).
