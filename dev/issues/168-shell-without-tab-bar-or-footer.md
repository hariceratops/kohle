# [feat] Shell without tab bar or footer, with palette, digit keys and `?` help

The shell shows one full-screen view at a time, chosen from the palette or `1`-`5`, with a help popup in place of the footer. First slice of `dev/specs/tui-panes-layout-spec.md`.

## Acceptance Criteria

- The tab bar and the footer are gone; the header shows `kohle`, the current view's name, the ledger path and the `READER` badge on a reader device.
- The palette (`:`, `ctrl+p`) lists Accounts, Net worth, Spending, Budget and History, fuzzy matching works (`networth` offers Net worth), and it offers no Statement view.
- `1` to `5` show the same five views; `escape` returns to the previous view and does nothing on the first; on Spending it still goes up one level first.
- `h` and `l` no longer switch views; `i`, `r`, `u`, `ctrl+r` and `q` keep their meaning and do not act while an input, filter, picker or the help is open.
- `?` and the palette's `Keys` entry open a popup listing the shell's keys and the current view's active keys, following state (`v` reads Chart, then Table after `v`); `escape` or `?` closes it; `?` typed in a text field types.
- Browsing, opening the help and switching views write no operation group, on a writer and on a reader device.
- `docs/tui.md` and `AGENTS.md` describe the shell without tabs or footer in this commit.
