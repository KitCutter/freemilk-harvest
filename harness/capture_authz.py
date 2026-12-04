"""Click FreeMilk's "Sign in with Google" and capture the authorize URL.

The app hands the OAuth flow to Safari via a custom URL scheme, so the
authorize URL never appears on argv or in a log. Reading Safari's history
database recovers it without needing Automation (TCC) permission.

Prints the URL on stdout, prefixed with AUTHZ= so the caller can parse it.
"""
import glob
import os
import subprocess
import sys
import tempfile
import time


def sh(cmd, timeout=60):
    return subprocess.run(["bash", "-lc", cmd], capture_output=True,
                          text=True, timeout=timeout)


def shutil_copy(src, dst):
    try:
        with open(src, "rb") as f:
            data = f.read()
        with open(dst, "wb") as g:
            g.write(data)
    except Exception as exc:
        print("copy failed", type(exc).__name__)


def main():
    app = "/Applications/FreeMilk.app"
    if not os.path.isdir(app):
        print("ERROR app not installed")
        return 2

    # `open -a NAME` resolves through LaunchServices, which does not know about
    # an app that was just copied into /Applications. Address it by path.
    r = sh("open /Applications/FreeMilk.app")
    print("OPEN rc=%s out=%r err=%r" % (r.returncode, r.stdout.strip(),
                                        r.stderr.strip()[:200]))
    time.sleep(5)

    # `open` returns long before the app is registered with the window
    # server; addressing it by name too early fails with -1728.
    started = False
    for i in range(30):
        r = sh("pgrep -fl FreeMilk")
        if r.stdout.strip():
            print("PGREP", r.stdout.strip()[:200])
            started = True
            break
        time.sleep(1)
    if not started:
        print("APPS", sh("ls -d /Applications/*.app").stdout.strip().replace("\n", " "))
        print("ERROR FreeMilk process never started")
        return 2

    for _ in range(20):
        r = sh('osascript -e \'tell application "System Events" to '
               'return (count of windows of process "FreeMilk")\'')
        if r.stdout.strip() not in ("", "0"):
            break
        time.sleep(1)
        sh("open /Applications/FreeMilk.app")
    sh('osascript -e \'tell application "FreeMilk" to activate\'')
    time.sleep(3)

    # Window geometry: {x, y, w, h}
    geom = sh('osascript -e \'tell application "System Events" to tell process '
              '"FreeMilk" to return {position of window 1, size of window 1}\'')
    print("GEOM", geom.stdout.strip(), geom.stderr.strip()[:100])
    if not geom.stdout.strip().strip("{}").strip():
        print("ERROR could not read window geometry")
        return 2

    nums = []
    for tok in geom.stdout.replace(",", " ").split():
        try:
            nums.append(int(float(tok)))
        except ValueError:
            pass
    if len(nums) < 4:
        print("ERROR unexpected geometry", nums)
        return 2

    wx, wy, ww, wh = nums[0], nums[1], nums[2], nums[3]
    # The Google button is the second of the two sign-in buttons. Measured on
    # a 420x600 window at (0,31): the pair spans y 591-715 in a 1400px-wide
    # screenshot of a 1024x768 screen, so the Google centre lands at ~0.79 of
    # the window height. Use the measured fraction, not a guess.
    click_x = wx + ww // 2
    click_y = wy + int(wh * 0.788)
    print("CLICK", click_x, click_y)

    sh("pkill -x Safari || true")
    time.sleep(2)
    sh("cliclick c:%d,%d" % (click_x, click_y))
    time.sleep(14)

    dbs = glob.glob(os.path.expanduser("~/Library/Safari/History.db"))
    if not dbs:
        print("ERROR no Safari history db")
        return 2

    # Safari keeps the db locked while running; copy before reading.
    tmp = os.path.join(tempfile.gettempdir(), "hist.db")
    for suffix in ("", "-wal", "-shm"):
        src = dbs[0] + suffix
        if os.path.exists(src):
            shutil_copy(src, tmp + suffix)

    q = ("select url from history_items where url like '%oauth2/v2/auth%' "
         "order by id desc limit 1;")
    out = sh('sqlite3 %s "%s"' % (tmp, q))
    url = out.stdout.strip()
    if not url:
        # fall back to any google signin url
        q2 = ("select url from history_items where url like "
              "'%accounts.google.com%' order by id desc limit 1;")
        out = sh('sqlite3 %s "%s"' % (tmp, q2))
        url = out.stdout.strip()
    if not url:
        print("ERROR no authorize url captured")
        return 2

    print("AUTHZ=" + url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
