# [feat] Calendar on Spending, Budget and the Net worth chart

The same calendar opens on the other three range headers, dimming their own refused days. Depends on 172.

## Acceptance Criteria

- `f` then `down` opens the calendar on the field's date on Spending, Budget and the Net worth chart, and choosing a day applies the range: Spending's bars match `kohle-cli spending` for it.
- On these three, the `from` calendar dims days after the `to`, and the `to` calendar dims days before the `from` and after today; a one-day range is allowed.
- Choosing tomorrow as a `to` leaves the field and view unchanged and shows `to: <tomorrow> is after today`.
- On Net worth with `from` emptied, the `to` calendar dims only the days after today, and choosing a `to` applies with `from` still `earliest`.
- On each of the four range headers, over a month either side of the applied range, a day is dim exactly when typing it and pressing `enter` is refused.
- `docs/tui.md` mentions the calendar on each range description in this commit.
