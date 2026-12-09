# [feat] Shared horizontal-bar widget with too-small handling

One widget draws both the budget and the spending bars. Depends on nothing; tested through a demo screen.

## Acceptance Criteria

- Draws one labelled horizontal bar per row, each optionally carrying a cap mark, a red segment past it, and a text note.
- As the width shrinks, axis labels drop first and then bar labels.
- Below the minimum size the widget shows a message naming the size it needs; a caller can ask for plain rows instead.
- A Textual pilot test shrinks below the minimum and resizes back: the message appears, the bars return, and the TUI keeps running.
- Only red is used (for the segment past the cap); nothing else is coloured.
