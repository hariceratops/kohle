# [test] Guarantees, narrow terminal, docs sweep, tape and gif

Close the feature: the guarantee tests cover the new surfaces, a narrow terminal works, and the docs, tape and gif match. Depends on 168 to 173.

## Acceptance Criteria

- The existing guarantee tests still pass and now cover cursor movement in Accounts, opening the calendar and help, and choosing dates, writing no operation group on a writer or a reader device.
- Every write is refused on a reader device, now including `m`; CLI output matches the baselines; no `UnitOfWork` appears in `kohle/app/tui/`.
- A pilot at 80×24 shows Accounts with both panes, opens the calendar and keeps running; resizing never crashes.
- `docs/tui.md` has no mention of tabs, a footer or a Statement view and describes every surface in the spec; `AGENTS.md`'s TUI sentence no longer says "on its own tab".
- `docs/demo/tui.tape` and its gif are regenerated with `uv run vhs`, and a frame check shows the panes and the header.
