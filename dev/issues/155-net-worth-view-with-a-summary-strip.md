# [feat] Net worth view with a summary strip

A read-only net-worth screen over `ValuedNetWorth`. Depends on 153.

## Acceptance Criteria

- A summary strip on top shows the total, the as-of date, and the number of estimated and stale holdings.
- Below it, a holdings table with a flag column marking stale and missing prices and estimated holdings, then the per-currency subtotals.
- It is a snapshot as of today with no period control. Stale and estimated values are amber; there is no other colour.
- The totals match `kohle-cli net-worth` on the same scratch ledger.
- The guide page covers the screen.
