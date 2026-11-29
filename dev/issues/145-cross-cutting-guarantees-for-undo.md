# [test] Guarantees that cover the whole undo feature

Closes the spec's feature-wide guarantees that no single slice owns. Depends on 137 to 144.

## Acceptance Criteria

- On a ledger where nothing was undone, every command except `list-operations` gives exactly today's output.
- Undo followed by redo restores every live row exactly, compared row by row.
- A crash part-way through an undo or redo leaves the ledger unchanged and records no group.
- The read-filter and write-recording guard tests cover every table.
- Every existing test not about `list-operations` output, or about one operation per changed column, passes unchanged; the tests and docs examples that check those are updated to the new output.
- `AGENTS.md` describes the audit-trail and soft-delete model (design §16.16 paragraph).
