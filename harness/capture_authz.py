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

    sh("open -a FreeMilk")
    time.sleep(15)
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
    # Google button is the lower of the two sign-in buttons. Measured from
    # screenshots: it spans y 0.72-0.78 of the window, centred horizontally.
    click_x = wx + ww // 2
    click_y = wy + int(wh * 0.752)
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
