#!/usr/bin/env bash
# Usage: scripts/lint_rtl.sh [module | rtl/x.sv (lints its users) | file.sv]...  (default: all modules)
# Fails on verilator errors or, when yosys is installed, if yosys cannot read and elaborate it;
# warnings are reported.
set -u
cd "$(dirname "$0")/.."

declare -A LIST TOP
MODS=
while IFS=$'\t' read -r name top list; do
  LIST[$name]=${list#./}; TOP[$name]=$top; MODS+=" $name"
done < <(python3 scripts/sweeps.py --list)
[ -n "$MODS" ] || { echo "sweeps.py --list failed" >&2; exit 2; }
fail=0

run() { # name top files...
  local name=$1 top=$2; shift 2
  local out rc yout
  out=$(verilator --lint-only -Wall -Wno-fatal --top-module "$top" "$@" 2>&1); rc=$?
  local w; w=$(grep -c '^%Warning' <<<"$out")
  if [ $rc -ne 0 ] || grep -q '^%Error' <<<"$out"; then
    echo "FAIL $name (verilator, $w warnings)"; grep -A3 '^%Error' <<<"$out" >&2; fail=1
  elif command -v yosys >/dev/null && ! yout=$(yosys -q -p "read_verilog -sv $*; hierarchy -check -top $top; proc" 2>&1); then
    echo "FAIL $name (yosys)"; grep -m3 -i 'error' <<<"$yout" >&2; fail=1
  else
    echo "ok   $name ($w warnings)"
  fi
  grep '^%Warning' <<<"$out"
}

mod_files() {
  local f=${LIST[$1]} d; d=$(dirname "$f")
  while read -r l; do [ -n "$l" ] && echo "$d/$l"; done < "$f"
}

declare -A DONE
lint_mod() { [ -n "${DONE[$1]:-}" ] && return; DONE[$1]=1; mapfile -t fs < <(mod_files "$1"); run "$1" "${TOP[$1]}" "${fs[@]}"; }

lint_users() { # every module whose source list includes rtl file $1
  local m hit=0
  for m in $MODS; do
    if grep -qE "(^|/)${1##*/}$" "${LIST[$m]}"; then lint_mod "$m"; hit=1; fi
  done
  [ $hit -eq 1 ] || echo "skip $1 (in no source list)"
}

lint_file() {
  local top; top=$(grep -o '^module [A-Za-z0-9_]*_axi' "$1" | head -1 | cut -d' ' -f2)
  local base=${1##*/}
  run "$1" "${top:-${base%.*}}" "$1"
}

if [ $# -eq 0 ]; then
  for m in $MODS; do lint_mod "$m"; done
else
  for a in "$@"; do
    if [ -n "${LIST[$a]:-}" ]; then lint_mod "$a"
    elif [[ $a == rtl/*.v || $a == rtl/*.sv ]]; then lint_users "$a"
    else lint_file "$a"; fi
  done
fi
exit $fail
