#!/bin/bash
# enrol.sh — full enrolment on the macOS runner, self-contained.
# Needs env: GOOGLE_RT (Google OAuth refresh token), ENC_KEY (openssl pass),
# GH_TOKEN + GITHUB_REPOSITORY (for the result comment).
# Self-posts each stage to issue #1 so a hang still leaves a trace.
set -uo pipefail
cd /tmp
CID="311745113120-qptt8h4kcsb3p2tbd8bpg3n9etvjf3km.apps.googleusercontent.com"
CURL="curl -sS --max-time 30"

post() {
    gh issue comment 1 -R "$GITHUB_REPOSITORY" --body "STAGE $1: $2" >/dev/null 2>&1 || true
}

# --- 1. DeviceCheck token ---------------------------------------------
cat > dc.swift <<'SW'
import DeviceCheck
import Foundation
let sem = DispatchSemaphore(value: 0)
DCDevice.current.generateToken { t, e in
    if let t = t { print("DCT=" + t.base64EncodedString()) }
    else { FileHandle.standardError.write(Data(("ERR " + (e?.localizedDescription ?? "?") + "\n").utf8)) }
    sem.signal()
}
_ = sem.wait(timeout: .now() + 45)
SW
swiftc -O -o dc dc.swift 2>dc.build || { post SWIFT "build fail"; cat dc.build; exit 1; }
post SWIFT "compiled"
( ./dc > dc.out 2>dc.err ) & DCPID=$!
for i in $(seq 1 24); do kill -0 $DCPID 2>/dev/null || break; sleep 5; done
kill -0 $DCPID 2>/dev/null && { kill -9 $DCPID; post DC "generateToken hung"; }
DCT=$(grep '^DCT=' dc.out 2>/dev/null | head -1 | cut -c5-)
if [ -z "${DCT:-}" ]; then
    post DC "FAIL: $(cat dc.out dc.err 2>/dev/null | head -3)"
    exit 1
fi
post DC "ok len=${#DCT}"

# --- 2. Google identity_token ------------------------------------------
T=$($CURL -X POST https://oauth2.googleapis.com/token \
    -H 'Content-Type: application/x-www-form-urlencoded' \
    -d "client_id=$CID&grant_type=refresh_token&refresh_token=$GOOGLE_RT")
IDT=$(printf '%s' "$T" | python3 -c 'import sys,json;print(json.load(sys.stdin)["id_token"])' 2>/dev/null)
AT=$(printf '%s' "$T" | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])' 2>/dev/null)
[ -n "${IDT:-}" ] || { post OAUTH "fail: $(printf '%s' "$T" | head -c 150)"; exit 1; }
post OAUTH "id_token minted"
UI=$($CURL -H "Authorization: Bearer $AT" https://www.googleapis.com/oauth2/v3/userinfo)
EMAIL=$(printf '%s' "$UI" | python3 -c 'import sys,json;print(json.load(sys.stdin)["email"])' 2>/dev/null)
NAME=$(printf '%s' "$UI" | python3 -c 'import sys,json;print(json.load(sys.stdin).get("name") or "")' 2>/dev/null)
post USERINFO "acct=$EMAIL"

# --- 3. enrol -----------------------------------------------------------
BODY=$(python3 - "$DCT" "$IDT" "$EMAIL" "$NAME" <<'PY'
import json,sys
print(json.dumps({"device_check_token":sys.argv[1],
                  "identity_token":sys.argv[2],
                  "user_info":{"email":sys.argv[3],"name":sys.argv[4]}}))
PY
)
DEVID=$(uuidgen)
RESP=$($CURL -w '\n%{http_code}' -X POST https://api.milq.ai/auth/google \
    -H 'content-type: application/json' -H 'accept: application/json' \
    -H 'accept-language: ja' -H 'x-client-type: phone_code' \
    -H 'x-app-version: 2.3.0' -H "x-device-id: $DEVID" \
    -H 'user-agent: PhoneCode/57 CFNetwork/3860.600.12 Darwin/25.5.0' \
    -d "$BODY")
CODE=$(printf '%s' "$RESP" | tail -1)
SESS=$(printf '%s' "$RESP" | sed '$d')
post ENROL "http=$CODE body[:160]=$(printf '%s' "$SESS" | head -c 160)"

RESULT="$SESS"
OK=$(printf '%s' "$SESS" | python3 -c 'import sys,json
try:
    d=json.load(sys.stdin); print("y" if d.get("access_token") else "n")
except Exception: print("n")')

if [ "$OK" = "y" ]; then
    ACCESS=$(printf '%s' "$SESS" | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
    CFG=$($CURL 'https://api.milq.ai/auth/configs?build_channel=phonecode&provider=milq' \
        -H "authorization: Bearer $ACCESS" -H 'accept: application/json' \
        -H 'x-client-type: phone_code' -H 'x-app-version: 2.3.0' \
        -H "x-device-id: $DEVID" \
        -H 'user-agent: PhoneCode/57 CFNetwork/3860.600.12 Darwin/25.5.0')
    post CONFIGS "len=${#CFG}"
    RESULT=$(B="$SESS" C="$CFG" python3 -c 'import json,os
print(json.dumps({"session":json.loads(os.environ["B"]),
                  "configs":json.loads(os.environ["C"])}))')
fi

# --- 4. post result (encrypted) ----------------------------------------
printf '%s' "$RESULT" | openssl enc -aes-256-cbc -pbkdf2 -a -A -pass env:ENC_KEY > enc.b64
gh issue comment 1 -R "$GITHUB_REPOSITORY" --body "ENCB64:$(cat enc.b64)" >/dev/null 2>&1 \
    && post DONE "encrypted result posted" \
    || post DONE "post failed"
echo "ENROLDONE"
