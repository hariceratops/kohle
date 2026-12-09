# [feat] Net-worth line chart with its own range

`v` on the Net worth screen shows net worth over time. Depends on 163 for the too-small handling only.

## Acceptance Criteria

- Two lines, market and cost, with cost dimmed; samples where any holding is estimated are amber.
- The chart has its own typed range, defaulting to the earliest entry through today; an emptied `from` or `to` takes that default, there is no stepping, and the CLI's range messages apply.
- A key cycles all, `mid-month` and `salary`, starting at all; the sample dated `to` is always shown.
- A line above the chart shows first, last, change, minimum and maximum at market.
- The plotted rows equal `kohle-cli net-worth-history` for the same range, and for each role as `--role` gives.
- No samples shows a one-line message, one sample shows that sample, and `v` returns to the unchanged snapshot.
- Any new dependency is pinned and installs on the Pi; below the minimum size the message points to `v`.
