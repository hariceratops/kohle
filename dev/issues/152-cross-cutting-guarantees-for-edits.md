# [test] Guarantees that cover the whole edit feature

Closes the spec's feature-wide guarantees that no single slice owns. Depends on 146 to 151.

## Acceptance Criteria

- Every existing command gives the same output as before, apart from the new `add-account` and `undo`/`redo` refusals.
- A crash part-way through an edit leaves the ledger unchanged and records no group.
- A reader device refuses every edit command through the existing guard.
- `AGENTS.md`, the README and the guide no longer say or imply that editing is missing.
