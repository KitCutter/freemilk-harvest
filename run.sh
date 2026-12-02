#!/bin/bash
# run.sh <GH_TOKEN> [REPO_NAME]
# Buat repo private, push workflow, trigger, lalu tunggu baris ssh.
#
# Upstream waited by grepping the run log for an "ssh token@host" line, which
# only ever worked with tmate. The workflow now uses upterm and posts the
# connection line as a comment on issue #1, so poll that instead.
set -eu
API=https://api.github.com

# Token resolution, first match wins:
#   1. $GH_TOKEN / $GITHUB_TOKEN in the environment
#   2. ~/.config/freemilk-harvest/token  (chmod 600, deliberately outside this repo)
#   3. `gh auth token`  (after `gh auth login`)
#   4. $1  — upstream behaviour; visible in `ps` and shell history, so last resort
TOKEN_FILE="${FREEMILK_GH_TOKEN_FILE:-$HOME/.config/freemilk-harvest/token}"

# gh is not on PATH on this host by default; probe the standard install spot.
find_gh() {
  if command -v gh >/dev/null 2>&1; then echo gh; return 0; fi
  for c in "/c/Program Files/GitHub CLI/gh.exe" \
           "/usr/local/bin/gh" "/opt/homebrew/bin/gh" "$HOME/bin/gh"; do
    [ -x "$c" ] && { echo "$c"; return 0; }
  done
  return 1
}
GH_BIN=$(find_gh || true)

FROM_ARGV=0
if [ -n "${GH_TOKEN:-}" ]; then
  T=$GH_TOKEN
elif [ -n "${GITHUB_TOKEN:-}" ]; then
  T=$GITHUB_TOKEN
elif [ -s "$TOKEN_FILE" ]; then
  T=$(tr -d ' \t\r\n' < "$TOKEN_FILE")
elif [ -n "${GH_BIN:-}" ] && "$GH_BIN" auth token >/dev/null 2>&1; then
  T=$("$GH_BIN" auth token)
elif [ -n "${1:-}" ]; then
  T=$1; FROM_ARGV=1
else
  echo "no token found. do one of:" >&2
  echo "  - export GH_TOKEN=<pat>" >&2
  echo "  - echo <pat> > $TOKEN_FILE && chmod 600 $TOKEN_FILE" >&2
  echo "  - 'gh auth login' (gh is at /c/Program Files/GitHub CLI/gh.exe)" >&2
  exit 2
fi

# With a token from env/file/gh, $1 is the repo name; from argv it is $2.
if [ "$FROM_ARGV" = 1 ]; then REPO=${2:-freemilk-harvest}; else REPO=${1:-freemilk-harvest}; fi

api() { curl -fsS -H "Authorization: Bearer $T" -H 'Accept: application/vnd.github+json' "$@"; }

USER=$(api "$API/user" | python3 -c 'import sys,json;print(json.load(sys.stdin)["login"])')
echo "user=$USER repo=$REPO"

api -X POST "$API/user/repos" \
  -d "{\"name\":\"$REPO\",\"private\":true,\"auto_init\":false}" >/dev/null 2>&1 \
  || echo "repo sudah ada"

# issue #1 is the command channel; the workflow posts the ssh line there.
api -X POST "$API/repos/$USER/$REPO/issues" \
  -d '{"title":"tmate","body":"runner command channel"}' >/dev/null 2>&1 || true

cd "$(dirname "$0")"
rm -rf .git
git init -q -b main
git add -A
git -c user.name="$USER" -c user.email="$USER@users.noreply.github.com" commit -qm "harvest"
git remote add origin "https://x-access-token:$T@github.com/$USER/$REPO.git"
git push -q -u origin main

api -X POST "$API/repos/$USER/$REPO/actions/workflows/remote-shell.yml/dispatches" \
  -d '{"ref":"main"}' && echo dispatched

# remote-shell.yml needs no SSH key: harness/remote_shell.py polls issue #1 for
# "!b64:<base64 cmd>" comments and posts the output back as a comment. It
# announces itself with "runner ready: ..." once the app is installed.
for i in $(seq 1 80); do
  sleep 15
  READY=$(api "$API/repos/$USER/$REPO/issues/1/comments?per_page=100" \
    | python3 -c '
import sys, json
for c in reversed(json.load(sys.stdin)):
    if (c.get("body") or "").startswith("runner ready:"):
        print(c["body"]); raise SystemExit
')
  [ -n "${READY:-}" ] && { echo "READY: $READY"; echo "next: ./rc.sh <<< \"open -a FreeMilk\""; exit 0; }
  echo "... menunggu runner ($i)"
done
echo "timeout — check: $GH_BIN run list -R $USER/$REPO"; exit 1