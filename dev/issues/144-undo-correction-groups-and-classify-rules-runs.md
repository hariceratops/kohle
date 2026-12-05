# [feat] Undo correction groups and `classify-rules` runs

Classifications and splits are filtered to live rows in every read, so the groups written by corrections and by `classify-rules` can be undone. Depends on 143.

## Acceptance Criteria

- Undoing a `classify-rules` run returns its lines to unclassified.
- Undo works for `reclassify`, `split-line`, `unsplit-line`, `join-transfer`, `unjoin-transfer`, `complete-remittance` and `uncomplete-remittance`; reports read as if each never ran.
- The correction commands themselves behave exactly as before, including the `corrected` label.
- The read guard covers classifications and splits (the filter itself lands in 140).
- The temporary list of tables undo may revert (design §15) is deleted.
- The guide's classification and splitting pages say when to use a correction and when to use undo.
