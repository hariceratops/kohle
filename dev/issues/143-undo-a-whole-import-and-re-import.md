# [feat] Undo a whole import and re-import the file

Import dedup applies to live entries only (the `journal_entries.reference` partial index lands in 142); classifications are soft-deleted, never destroyed. Depends on 142.

## Acceptance Criteria

- Importing a statement into the wrong account, undoing the group, then importing the same file into the same account writes the entries anew; the first import appears in no report.
- A mirror row that the import absorbed, or a fall-through it cancelled, is restored to its earlier state.
- Undoing an import is refused, naming the blocking groups and writing nothing, if a later group reclassified, split, joined or completed one of its lines, or a later import absorbed it.
- Undone classifications stay in their table as soft-deleted rows.
- Tested end to end with the fixture statements.
- The guide's import page shows undo and re-import.
