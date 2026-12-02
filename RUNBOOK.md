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

`harness/remote_shell.py` and `harness/pwlogin.py` are upstream code, unchanged.
`rc.py` / `rc.sh` / `run.sh` are unchanged too — note their `Bearer ***` in this
checkout is the upstream redaction of a shell variable, not a literal secret.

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
the harvest needs is a macOS host, which the runner provides.

Keychain items the app writes (string table of the main binary):

```
com.neelmakhecha.milq.auth          com.neelmakhecha.phonecode.aiProviders
com.neelmakhecha.milq.accessToken   com.neelmakhecha.phonecode.chatgpt
com.neelmakhecha.milq.refreshToken  com.neelmakhecha.phonecode.github
```

`DCDevice` / `generateTokenWithCompletionHandler` are present, so enrolment is
still attestation-gated on the client. The harvest sidesteps that by driving the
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

## To actually run it

Needs two things this machine does not have:

1. **A GitHub token** with `repo` + `workflow` (classic PAT). Nothing is stored
   here — `gh` is not logged in and no credential is cached.
2. **An SSH public key registered on the GitHub account** that triggers the run.
   `limit-access-to-actor: true` only admits keys on that account; without one
   upterm starts no session.

```bash
export GH_TOKEN=<pat>
bash run.sh "$GH_TOKEN" freemilk-harvest      # creates repo, pushes, dispatches
```

`run.sh` still greps for an `ssh <token>@<host>` line from the run log; with
upterm the line is posted as an issue comment instead, so read issue #1:

```bash
gh issue view 1 -R <user>/freemilk-harvest --comments
ssh <session-id>@uptermd.upterm.dev            # then, on the runner:
open -a FreeMilk
screencapture -x /tmp/s.jpg
security find-generic-password -s com.neelmakhecha.milq.auth -w
security find-generic-password -s com.neelmakhecha.milq.refreshToken -w
```

## Two things to keep in mind

- Running a general-purpose shell on a runner for hours is outside GitHub
  Actions' acceptable use (CI/CD only), and it is what the upstream repo did.
- Upstream left a live Google account's email and password in a **public** issue
  thread (18 occurrences) plus 8 full-length JWTs. If you push this anywhere
  public, do not carry `shots/` or any issue history across.
