# [feat] Spending screen on tab 7

A new screen with spending bars per expense category, a typed range and drill-down. Depends on 162 and 163.

## Acceptance Criteria

- A typed range starts as the 30 days ending today, with `f`, `tab`, `enter`, `escape` and `[`/`]` as on the statement; bad input shows the CLI's messages and keeps the last applied range.
- One bar per category, largest first, labelled with amount and share, on one money scale; rows past the height scroll with `j`/`k`, `gg`/`G`.
- Accounts that net below zero are listed as text below the bars, and a strip shows total, range and drill path.
- `enter` drills into sub-accounts over the same range, `escape` goes up one level (global back at the top), `enter` on a leaf says it has no sub-accounts, and a range change keeps the level.
- The rows and amounts at each level equal `kohle-cli spending`'s for the same range.
- No spending shows a one-line message; below the minimum size the rows show as plain text without bars.
- Works on a reader device; the tab, footer key and palette entry exist.
