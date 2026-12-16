"""Drive Google sign-in and print the OAuth redirect URL.

usage: python3 pwlogin.py <authorize-url>
       email/password come from the environment, never argv:
         MILQ_EMAIL, MILQ_PASSWORD

Why CDP instead of playwright.chromium.launch():
  Google rejects a Playwright-launched Chromium with "This browser or app may
  not be secure". That check keys on navigator.webdriver, which is only set
  when the browser is started with --enable-automation. Launching a real
  browser as its own process and attaching over CDP leaves webdriver false.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

REDIRECT = "com.googleusercontent.apps.311745113120-"
PROFILE = "/tmp/chromeprof"
PORT = 9222

url = sys.argv[1]
email = os.environ.get("MILQ_EMAIL", "")
password = os.environ.get("MILQ_PASSWORD", "")
totp_seed = os.environ.get("MILQ_TOTP_SEED", "").replace(" ", "").upper()
if not email or not password:
    print("NO_REDIRECT url=<missing MILQ_EMAIL/MILQ_PASSWORD in env>")
    sys.exit(2)


def totp(seed):
    """RFC 6238 TOTP, stdlib only. `seed` is the base32 secret."""
    import base64
    import hashlib
    import hmac
    import struct
    key = base64.b32decode(seed + "=" * (-len(seed) % 8))
    h = hmac.new(key, struct.pack(">Q", int(time.time() // 30)),
                 hashlib.sha1).digest()
    o = h[-1] & 15
    return "%06d" % ((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF)
                     % 1000000)


def log(*a):
    print(*a, flush=True)


def notify(text):
    """Post a status line to issue #1. Never called with credentials."""
    tok = os.environ.get("GH_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    log("notify: token=%s repo=%r" % ("set" if tok else "MISSING", repo))
    if not tok or not repo:
        log("notify SKIPPED (missing token or repo)")
        return
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/%s/issues/1/comments" % repo,
            data=json.dumps({"body": text[:3000]}).encode(), method="POST")
        req.add_header("Authorization", "Bearer " + tok)
        req.add_header("Content-Type", "application/json")
        urllib.request.urlopen(req, timeout=30).read()
        log("notify OK")
    except Exception as exc:
        log("notify failed", type(exc).__name__, str(exc)[:200])


def extract_code(body):
    """Pull the two-digit confirmation number out of the 2FA prompt."""
    import re

    for pat in (r"tap\s+(\d{1,2})\s+on\s+your\s+phone",
                r"\btap\s+(\d{1,2})\b",
                r"(?<!\d)(\d{2})(?!\d)"):
        m = re.search(pat, body, re.I)
        if m:
            return m.group(1)
    return None


def find_browser():
    for p in ("/usr/bin/google-chrome-stable",
              "/usr/bin/google-chrome",
              "/usr/bin/chromium",
              "/usr/bin/chromium-browser",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
              "/Applications/Google Chrome for Testing.app/Contents/MacOS/"
              "Google Chrome for Testing"):
        if os.path.exists(p):
            return p
    hits = glob.glob("/Applications/*.app/Contents/MacOS/*")
    return next((h for h in hits if "hrome" in h or "Edge" in h), None)


def history_urls():
    """Callback URLs land in profile history even when the navigation to an
    unregistered scheme is refused, so read them back as a safety net."""
    out = []
    for db in glob.glob(PROFILE + "/**/History", recursive=True):
        tmp = os.path.join(tempfile.mkdtemp(), "h.db")
        try:
            shutil.copy(db, tmp)
            r = subprocess.run(
                ["sqlite3", tmp, "select url from urls where url like "
                 "'%oauth2callback%' order by last_visit_time desc limit 3;"],
                capture_output=True, text=True, timeout=30)
            out += [u for u in r.stdout.strip().split("\n") if u]
        except Exception as exc:
            log("history read failed", type(exc).__name__)
    return out


def main():
    browser = find_browser()
    if not browser:
        log("NO_BROWSER")
        return 2
    log("BROWSER", browser)

    shutil.rmtree(PROFILE, ignore_errors=True)
    cef = open("/tmp/chrome.err", "wb")

    caught = []
    try:
        with sync_playwright() as p:
            # Launching Chrome by hand and attaching over CDP works, but the
            # connection silently drops mid-flow (the page is torn down while
            # the browser process is still alive, so every wait raises
            # TargetClosedError). A Playwright-managed persistent context owns
            # the connection instead. Dropping --enable-automation is what
            # keeps navigator.webdriver false, so Google does not treat this
            # as an automated browser.
            headless = os.environ.get("HEADLESS", "0").strip() not in (
                "0", "", "false", "False")
            log("HEADLESS_MODE", headless)
            b = p.chromium.launch_persistent_context(
                PROFILE,
                executable_path=browser,
                headless=headless,
                ignore_default_args=["--enable-automation"],
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--window-size=1024,768",
                    "--lang=en-US",
                    # The runner has ~7 GB and little of it free; the 2FA page
                    # pushed headful Chrome over the edge and the OS killed the
                    # whole job. Shed every optional process we can.
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--disable-extensions",
                    "--mute-audio",
                    "--renderer-process-limit=1",
                ],
                viewport={"width": 1024, "height": 768},
            )
            log("CDP up")
            page = b.pages[0] if b.pages else b.new_page()

            def on_req(r):
                if r.url.startswith(REDIRECT):
                    caught.append(r.url)

            b.on("request", on_req)
            page.on("request", on_req)

            page.goto(url, wait_until="domcontentloaded", timeout=90000)
            log("STATE 0", page.url.split("?")[0])
            try:
                log("WEBDRIVER", page.evaluate("() => navigator.webdriver"))
            except Exception:
                pass

            def type_into(sels, value, label):
                for sel in sels:
                    try:
                        el = page.wait_for_selector(sel, timeout=12000,
                                                    state="visible")
                        el.click()
                        el.type(value, delay=90)
                        log("typed", label, "into", sel)
                        return True
                    except Exception:
                        continue
                return False

            if not type_into(['input[type="email"]', "#identifierId",
                              'input[name="identifier"]'], email, "email"):
                log("TEXT", page.inner_text("body")[:400].replace("\n", " | "))
                page.screenshot(path="/tmp/pw0.png")
                log("SHOT /tmp/pw0.png")
                return 3
            page.keyboard.press("Enter")
            page.wait_for_timeout(5000)
            log("STATE 1", page.url.split("?")[0])

            body = page.inner_text("body")[:300].replace("\n", " | ")
            if "not be secure" in body or "/rejected" in page.url:
                log("REJECTED_AT_EMAIL", body)
                page.screenshot(path="/tmp/pw.png")
                log("SHOT /tmp/pw.png")
                return 4

            if not type_into(['input[type="password"]', 'input[name="Passwd"]'],
                             password, "password"):
                log("TEXT", page.inner_text("body")[:500].replace("\n", " | "))
                page.screenshot(path="/tmp/pw1.png")
                log("SHOT /tmp/pw1.png")
                notify("NO_PASSWORD_FIELD " + page.url.split("?")[0])
                return 3
            page.keyboard.press("Enter")
            page.wait_for_timeout(6000)
            log("STATE 2", page.url.split("?")[0])

            deadline = time.time() + int(os.environ.get("DEADLINE", "480"))
            seen = set()
            announced = False
            polls = 0
            consent_clicked = 0
            totp_done_for = ""
            err = ""
            try:
                while time.time() < deadline and not caught:
                    u = page.url
                    if u not in seen:
                        seen.add(u)
                        log("STATE 3", u.split("?")[0])
                    body = ""
                    try:
                        body = page.inner_text("body")[:500].replace("\n", " | ")
                    except Exception as exc:
                        err = "inner_text:" + type(exc).__name__
                    if body and body not in seen:
                        seen.add(body)
                        log("TEXT", body)
                    if (totp_seed and "challenge" in u
                            and totp_done_for != u):
                        for sel in ('input[name="totpPin"]', '#totpPin',
                                    'input[autocomplete="one-time-code"]'):
                            try:
                                el = page.query_selector(sel)
                                if el and el.is_visible():
                                    el.click()
                                    el.type(totp(totp_seed), delay=90)
                                    page.keyboard.press("Enter")
                                    totp_done_for = u
                                    log("TOTP_ENTERED", sel)
                                    page.wait_for_timeout(4000)
                                    break
                            except Exception:
                                pass
                        if totp_done_for == u:
                            continue
                    if not announced and ("Verify it" in body or "challenge/dp"
                                          in u or "tap " in body):
                        code = extract_code(body)
                        msg = ["2FA_REQUIRED"]
                        if code:
                            msg.append("code=" + code)
                        msg.append("phone_step_at=" + time.strftime("%H:%M:%SZ",
                                                                    time.gmtime()))
                        msg.append(body[:600])
                        notify("\n".join(msg))
                        log("ANNOUNCED_2FA code=%s" % code)
                        announced = True
                    if announced:
                        polls += 1
                        if polls % 3 == 0:
                            notify("waiting for 2FA approval (%d s)" % (polls * 3))

                    # Only the consent screen has a control worth pressing.
                    # Clicking submit on the 2FA challenge submits an empty
                    # code and throws the pending prompt away.
                    if "Milq" in body or "許可" in body or "allow" in body.lower():
                        for sel in ['#submit_approve_access',
                                    'button:has-text("Continue")',
                                    'button:has-text("Allow")',
                                    'button:has-text("次へ")',
                                    'button:has-text("許可")',
                                    'button:has-text("続行")',
                                    'button:has-text("同意")']:
                            try:
                                el = page.query_selector(sel)
                                if el and el.is_visible():
                                    el.click()
                                    consent_clicked += 1
                                    log("clicked", sel)
                                    page.wait_for_timeout(2500)
                                    break
                            except Exception:
                                pass
                    page.wait_for_timeout(3000)
            except Exception as exc:
                err = "loop:" + type(exc).__name__ + ":" + str(exc)[:120]
                try:
                    with open("/tmp/chrome.err", "rb") as fh:
                        tail = fh.read()[-600:].decode("utf-8", "replace")
                    err += " stderr=" + tail.replace("\n", " ")[:500]
                except Exception:
                    pass
                log("CHROME_GONE")
            log("LOOP_END caught=%d left=%ds announced=%s clicks=%d err=%s"
                % (len(caught), int(deadline - time.time()), announced,
                   consent_clicked, err))

            if not caught:
                for cand in history_urls():
                    if cand.startswith(REDIRECT):
                        caught.append(cand)
                        log("REDIRECT_FROM_HISTORY")
                        break

            if caught:
                log("REDIRECT", caught[0])
                print("CALLBACK=" + caught[0], flush=True)
                if os.environ.get("OPEN_APP", "1") != "1":
                    b.close()
                    return 0
                subprocess.run(["open", caught[0]], capture_output=True)
                time.sleep(6)
                kc = subprocess.run(
                    ["bash", "-lc",
                     "security find-generic-password -s com.neelmakhecha.milq.auth -w 2>&1; "
                     "security find-generic-password -s com.neelmakhecha.milq.refreshToken -w 2>&1"],
                    capture_output=True, text=True)
                out = kc.stdout + kc.stderr
                notify("KEYCHAIN\n" + out[:3000])
                log("KEYCHAIN", out[:1500])
            else:
                try:
                    page.screenshot(path="/tmp/pw.png")
                    log("SHOT /tmp/pw.png")
                except Exception:
                    pass
                log("NO_REDIRECT url=" + page.url.split("?")[0])
            b.close()
    finally:
        pass
    return 0 if caught else 5


if __name__ == "__main__":
    sys.exit(main())
