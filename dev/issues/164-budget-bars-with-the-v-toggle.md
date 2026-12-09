# [feat] Budget bars with the `v` toggle

`v` on the Budget screen switches between the table and a bar per cap period. Depends on 163.

## Acceptance Criteria

- The chart has one bar per `kohle-cli budget` cap-period row, grouped by account, over the screen's range.
- Each bar is scaled to its own cap and labelled with spent and cap; the running period is labelled `day N of M`.
- A red segment appears exactly on the over-cap rows, and the overshoot amount stays readable however far past the cap.
- The Unclassified and uncapped totals appear as text under the chart, not as bars.
- The chart shares the screen's range, strip and range keys; `v` returns to the unchanged table.
- No caps shows a one-line message, and a failed read shows its error and empties the chart.
- Below the minimum size the message points to `v`. `v` is in the footer and the palette.
