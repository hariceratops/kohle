# [feat] `set-entry-description`

The description of an entry that was not imported can be edited. Depends on 146. Spec: edit-and-update.

## Acceptance Criteria

- `set-entry-description` changes the description of entries from `record` and `record-split`, and of kohle's adjusting, mirror, split, completion and reversal entries.
- An empty description is accepted.
- Imported entries, both cash rows and broker trades, are refused and nothing is written.
- Date, lines and reference are unchanged.
- The edit is one labelled group that undoes and redoes; setting the current text writes nothing and says so.
- The guide has checked `console` examples with fictional data.
