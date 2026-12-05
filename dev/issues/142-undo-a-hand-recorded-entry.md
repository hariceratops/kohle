# [feat] Undo a hand-recorded entry

Journal entries and their lines are filtered to live rows in every read, and refusal (c) is added: the lot replay runs after the revert in the same transaction. Depends on 141.

## Acceptance Criteria

- After recording 50.00 from Checking to Groceries and undoing it, `balance Checking`, `balance Groceries`, `net-worth` and `net-worth-history` match their output from before the entry, and `entries-in-period` no longer lists it.
- `record-split` groups undo the same way.
- Refusal (c): after buying 10 of a security and selling 10, undoing the buy is refused, names the sale's group, and writes nothing.
- The read guard covers journal entries and lines (the filter itself lands in 140).
- Migration c makes `journal_entries.reference` a partial unique index over live rows.
- The guide's recording page shows undoing a mistaken entry.
