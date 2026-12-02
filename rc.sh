#!/bin/bash
# rc.sh 'command' -> kirim ke runner macOS (base64), tunggu, cetak balasan
set -eu
R=${FREEMILK_REPO:-KitCutter/freemilk-harvest}
API=https://api.github.com/repos/$R/issues/1/comments
# Token from the environment or gh's credential store — never argv.
T=${GH_TOKEN:-${GITHUB_TOKEN:-}}
if [ -z "$T" ]; then
  for c in gh "/c/Program Files/GitHub CLI/gh.exe"; do
    if "$c" auth token >/dev/null 2>&1; then T=$("$c" auth token); break; fi
  done
fi
[ -n "$T" ] || { echo "no GH token (set GH_TOKEN or run gh auth login)" >&2; exit 2; }
g() { curl -sS -H "Authorization: Bearer $T" -H 'Accept: application/vnd.github+json' "$@"; }
last=$(g "$API?per_page=100&sort=created&direction=desc" | python3 -c 'import sys,json;c=json.load(sys.stdin);print(max([x["id"] for x in c]) if c else 0)')
cmd=$(cat)
body=$(CMD="$cmd" python3 -c 'import os,json,base64;print(json.dumps({"body":"!b64:"+base64.b64encode(os.environ["CMD"].encode()).decode()}))')
g -X POST "$API" -d "$body" >/dev/null
for i in $(seq 1 200); do
  sleep 3
  out=$(g "$API?per_page=50&sort=created&direction=desc" | LAST="$last" python3 -c '
import sys,json,os
last=int(os.environ["LAST"]); cs=json.load(sys.stdin)
for c in cs:
    if c["id"]>last and not c["body"].startswith("!"):
        print(c["body"]); break
')
  if [ -n "${out:-}" ]; then echo "$out"; exit 0; fi
done
echo "(timeout)"; exit 1
