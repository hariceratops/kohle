# Regenerate from the repository root: uv run vhs docs/demo/tui.tape
# Needs the system tools vhs, ttyd and ffmpeg. Not Python dependencies.
# The ledger is the dummy one from dev/beta-sandbox.sh, built in a temp dir,
# with its two food expenses moved under a Food category so Spending can drill.

Output docs/demo/tui.gif

Set Shell bash
Set FontSize 15
Set Width 1500
Set Height 800
Set WaitPattern /\$$/
Set WaitTimeout 300s
Set TypingSpeed 60ms

Hide
Type `PS1='$ '` Enter
Type `D=$(mktemp -d); KOHLE_SANDBOX=$D dev/beta-sandbox.sh --no-tui >/dev/null` Enter
Wait
Type `export KOHLE_DB=$D/kohle.db XDG_CONFIG_HOME=$D/config` Enter
Type `kohle-cli account add Food --type expense >/dev/null; kohle-cli account move Groceries Food >/dev/null; kohle-cli account move Restaurants Food >/dev/null; clear` Enter
Sleep 1s
Show

Type "kohle-tui" Enter
Sleep 2s
Type "jjjj" Sleep 2s
Type ">>" Sleep 2s
Type "l" Sleep 1s
Type "h" Sleep 1s
Type "?" Sleep 2s
Escape Sleep 1s
Type ":" Sleep 1s
Type "networth" Sleep 1s
Enter Sleep 2s
Type "v" Sleep 3s
Type "v" Sleep 1s
Type "3" Sleep 3s
Enter Sleep 2s
Escape Sleep 2s
Type "f" Sleep 1s
Down Sleep 2s
Type "[" Sleep 2s
Enter Sleep 3s
Type "4" Sleep 2s
Type "v" Sleep 3s
Type "v" Sleep 1s
Type "5" Sleep 2s
Type "6" Sleep 2s
Type "1" Sleep 1s
Type "q"
Sleep 1s
