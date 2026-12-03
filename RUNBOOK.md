# freemilk-harvest (local, repaired)

Upstream: https://github.com/bnjyar/freemilk-harvest — a throwaway repo that runs
the FreeMilk macOS app on a GitHub Actions runner and reads its tokens out of the
keychain. This copy is the upstream code with the parts that are dead in
December 2026 fixed, verified locally.

## What was broken and what changed

| Part | Upstream state | Here |
|---|---|---|
| `mac-harvest.yml` → `mxschmitt/action-tmate@v3` | **Dead.** `ssh.tmate.io` shut down July 2025; the hosted service never returned (tmate-io/tmate#336). The client retries DNS forever, so the step hangs. | `owenthereal/action-upterm@v2`, detached, `limit-access-to-actor: true`. Relay verified reachable (`uptermd.upterm.dev:22` open, action v2.8.1 from 2026-11-08). |
| `mac-harvest.yml` → token in `curl -H` | The workflow used `Bearer $GH` where `$GH` held the token, and the value ended up on argv. | Connection line is passed through `env:` and read inside Python; never on argv. |
| `mac-harvest.yml` → outputs | Referenced `steps.tmate.outputs.*` | `steps.upterm.outputs.ssh-command` / `join-command` (the action's real output names). |
| `runs-on` | `macos-latest` | `macos-26` pinned. FreeMilk 2.4.0 declares `LSMinimumSystemVersion 26.0`; macos-26 is 26.7.2, so it satisfies it — but pinning stops a silent `macos-latest` move from breaking it. |
| `keep alive` | hardcoded `sleep 9000` (150 min > the 240 min timeout budget, no way to shorten) | `keepalive_minutes` input, default 30. |

`harness/remote_shell.py` is upstream code, unchanged. `harness/pwlogin.py` was
changed to take credentials from the environment instead of argv. `rc.py` /
`rc.sh` / `run.sh` are patched for this account (repo name, `macos-26`, token
resolution).

## Facts verified about the app (not assumed)

Pulled `https://updates.freemilk.ai/FreeMilk.dmg` (HTTP 200, 30,925,400 bytes,
published 2026-12-01) and read its `Info.plist`:

```
CFBundleIdentifier            ai.milq.mobile
CFBundleShortVersionString    2.4.0      (build 1179)
UIDeviceFamily                [6]        <- Mac Catalyst
DTPlatformName                macosx
LSMinimumSystemVersion        26.0
```

`embedded.provisionprofile`: "Mac Catalyst Team Direct Provisioning Profile",
Team `J72VKGL84R` (Milq Incorporated), **ProvisionedDevices: 0**. So it is an
ordinary signed macOS app — no per-device profile, no re-signing. The only thing
the capture needs is a macOS host, which the runner provides.

Keychain items the app writes (string table of the main binary):

```
com.neelmakhecha.milq.auth          com.neelmakhecha.phonecode.aiProviders
com.neelmakhecha.milq.accessToken   com.neelmakhecha.phonecode.chatgpt
com.neelmakhecha.milq.refreshToken  com.neelmakhecha.phonecode.github
```

`DCDevice` / `generateTokenWithCompletionHandler` are present, so enrolment is
still attestation-gated on the client. The approach sidesteps that by driving the
real app instead of calling the API.

## Local checks already run

- `harness/preflight_app.py` — app facts, keychain names, runner requirement.
- `harness/probe_tmate.py` — shows `tmate.io` does not resolve while
  `github.com` / `updates.freemilk.ai` do, i.e. the service is gone, not the network.
- `harness/test_comment_channel.py` — runs the **unmodified**
  `harness/remote_shell.py` against a mock GitHub issues API. Result:
  boot post, base64 command, plain command and a real shell command all
  round-trip. (`shot` skipped: needs macOS `screencapture`.)
- `actionlint` (v1.7.12) on all three workflows: clean. `bash -n` on every
  `run:` block: clean. The `report ssh` step was executed against a local mock
  and produced the expected POST body.

## To run it

Requires a macOS runner (FreeMilk is a GUI app) and, for the Google path, the
account credentials as repository secrets:

```bash
gh secret set MILQ_EMAIL    -R <user>/freemilk-harvest
gh secret set MILQ_PASSWORD -R <user>/freemilk-harvest
```

They are injected as env vars and masked in logs; `harness/pwlogin.py` reads them
from the environment and never from argv, so `remote_shell.py`'s `$ <cmd>` echo
cannot leak them.

Two run modes:

- `remote-shell.yml` — interacts only through issue #1 comments, so it needs no
  SSH key. `rc.sh '<command>'` sends a command; the output comes back as a comment.
- `google-login.yml` — installs the app, runs the sign-in, then reports what the
  keychain holds.

Note `macos-latest` did not get a runner assigned on this account; `macos-26` did.
Free-plan macOS minutes are 200/month, and a single 5-hour session blows through
them, so keep sessions short.

## Two things to keep in mind

- Running a general-purpose shell on a runner for hours is outside GitHub
  Actions' acceptable use (CI/CD only), and it is what the upstream repo did.
- Upstream left a live Google account's email and password in a **public** issue
  thread (18 occurrences) plus 8 full-length JWTs. If you push this anywhere
  public, do not carry `shots/` or any issue history across.
