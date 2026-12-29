#!/usr/bin/env bash
# Builds a throwaway ledger with dummy data and starts kohle-tui against it.
# Nothing touches your real ledger or config: KOHLE_DB and XDG_CONFIG_HOME
# point into the sandbox directory.
#
#   dev/beta-sandbox.sh            fresh sandbox in ./.sandbox, then the TUI
#   dev/beta-sandbox.sh --reader   same, with ledger.mode = reader
#   dev/beta-sandbox.sh --no-tui   build only, print the exports
#   dev/beta-sandbox.sh --empty    init only, no dummy data: for importing your
#                                  own past statements
#   dev/beta-sandbox.sh --keep     reuse the sandbox as it is, wipe nothing
#
# Real statements: put them in $KOHLE_SANDBOX/import (default .sandbox/import,
# git-ignored), add your accounts with kohle-cli, then import from the TUI.
# `kohle-cli snapshot DEST` saves a copy before an experiment.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
box="${KOHLE_SANDBOX:-$root/.sandbox}"
mode=writer
launch=1
empty=0
keep=0
for arg in "$@"; do
  case "$arg" in
    --reader) mode=reader ;;
    --no-tui) launch=0 ;;
    --empty) empty=1 ;;
    --keep) keep=1 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

if [ "$keep" = 0 ]; then
  rm -rf "$box"
fi
mkdir -p "$box/config/kohle" "$box/import"
export KOHLE_DB="$box/kohle.db"
export XDG_CONFIG_HOME="$box/config"
export KOHLE_PRICE_FILE="$box/import/prices.csv"
cd "$root"
cli=(uv run --quiet kohle-cli)

if [ "$keep" = 1 ] && [ -f "$KOHLE_DB" ]; then
  [ "$launch" = 1 ] && exec uv run kohle-tui
  exit 0
fi

echo 'workday-calendar = "DE-BW"' > "$box/config/kohle/init.toml"
"${cli[@]}" init >/dev/null

if [ "$empty" = 0 ]; then
"${cli[@]}" account add Assets --type asset >/dev/null
"${cli[@]}" account add Checking --type asset --iban DE89370400440532013000 --parent Assets >/dev/null
"${cli[@]}" account add Savings --type asset --parent Assets >/dev/null
"${cli[@]}" account add Broker --type asset --parent Assets >/dev/null
"${cli[@]}" account add Salary --type income >/dev/null
"${cli[@]}" account add Rent --type expense >/dev/null
"${cli[@]}" account add Groceries --type expense >/dev/null
"${cli[@]}" account add Restaurants --type expense >/dev/null
"${cli[@]}" account add Fees --type expense >/dev/null
"${cli[@]}" unit add ACME "Acme Global Equity" --kind security >/dev/null
"${cli[@]}" unit add GLOBEX "Globex Industrial" --kind security >/dev/null

"${cli[@]}" record 2026-01-01 "Opening balance" 4000 --from Salary --to Checking >/dev/null
for m in 01 02 03 04 05 06 07 08 09 10 11; do
  "${cli[@]}" record "2026-$m-25" "Salary $m" 2500 --from Salary --to Checking >/dev/null
  "${cli[@]}" record "2026-$m-01" "Rent $m" 950 --from Checking --to Rent >/dev/null
  "${cli[@]}" record "2026-$m-09" "Groceries $m" 210.40 --from Checking --to Groceries >/dev/null
  "${cli[@]}" record "2026-$m-17" "Groceries $m" 180.75 --from Checking --to Groceries >/dev/null
  "${cli[@]}" record "2026-$m-21" "Dinner out $m" 95 --from Checking --to Restaurants >/dev/null
done
"${cli[@]}" record 2026-10-21 "Birthday dinner" 160 --from Checking --to Restaurants >/dev/null
"${cli[@]}" record 2026-06-03 "Move to savings" 1500 --from Checking --to Savings >/dev/null
"${cli[@]}" record 2026-03-06 "Buy ACME" 10 --from Checking --to Broker --to-unit ACME --to-price 100 >/dev/null
"${cli[@]}" record 2026-03-07 "Buy GLOBEX" 5 --from Checking --to Broker --to-unit GLOBEX --to-price 40 >/dev/null

"${cli[@]}" spending-cap set Groceries 300 "day 1" --from 2026-01-01 >/dev/null
"${cli[@]}" spending-cap set Restaurants 150 "workday 25" --from 2026-01-01 >/dev/null

cat > "$box/import/prices.csv" <<'P'
identifier,date,close
ACME,2026-03-31,98.40
ACME,2026-11-30,110.50
GLOBEX,2026-03-31,41.10
P
"${cli[@]}" price set-source ACME file ACME >/dev/null
"${cli[@]}" price set-source GLOBEX file GLOBEX >/dev/null
"${cli[@]}" price fetch >/dev/null || true

cp tests/fixtures/deutsche_bank_statement.csv "$box/import/statement.csv"
fi

if [ "$mode" = reader ]; then
  printf '[ledger]\nmode = "reader"\n' > "$box/config/kohle/config.toml"
fi

cat <<M
Sandbox ready in $box ($mode)
  import dir  : $box/import  (kohle-deutsche-bank and kohle-simple-broker plugins)
  to use it from any shell:
    export KOHLE_DB=$KOHLE_DB XDG_CONFIG_HOME=$XDG_CONFIG_HOME KOHLE_PRICE_FILE=$KOHLE_PRICE_FILE
M
[ "$launch" = 1 ] && exec uv run kohle-tui
exit 0
