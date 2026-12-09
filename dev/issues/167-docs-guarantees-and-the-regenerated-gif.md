# [test] Docs, guarantees and the regenerated gif

Cross-cutting checks and documentation for the whole feature. Depends on 162 to 166.

## Acceptance Criteria

- Opening, toggling, drilling and refreshing every chart leaves `list-operations` unchanged, including on a reader device.
- Each chart shows the too-small message below the minimum size and recovers on resize without crashing.
- Every screen survives a `Result` error (the criterion left open from 161).
- Existing CLI output and the TUI tables are unchanged.
- `docs/tui.md` covers the Spending screen, the `v` toggles, the chart keys and the too-small behaviour.
- The reports guide documents `kohle-cli spending` with checked `console` examples, and the command reference is regenerated.
- `AGENTS.md`'s TUI description mentions the charts.
- `docs/demo/tui.gif` is regenerated from `docs/demo/tui.tape`, and the README shows it above the CLI taste.
