"""Press FreeMilk's "Sign in with Google" and read the authorize URL back out of
Safari's history -- without screencapture and without walking the whole
Accessibility tree.

Both of those are suspected of wedging the runner's window server: after the
full capture_authz.py ran, the VM reported a shutdown signal about a minute
later, every time. This version keeps only what the URL needs: window
geometry, a coordinate click, and a sqlite read of the copied History.db.
"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time

APP = "/Applications/FreeMilk.app"
FRACS = (0.788, 0.735, 0.84, 0.70, 0.86)


def sh(cmd, timeout=90):
    try:
        return subprocess.run(["bash", "-lc", cmd], capture_output=True,
                              text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", "timeout")


def read_history(dbs):
    tmp = os.path.join(tempfile.gettempdir(), "hist.db")
    for suffix in ("", "-wal", "-shm"):
        src = dbs[0] + suffix
        if os.path.exists(src):
            try:
                shutil.copyfile(src, tmp + suffix)
            except Exception as exc:
                print("copy failed", type(exc).__name__)
    q = ("select url from history_items where url like '%oauth2/v2/auth%' "
         "order by id desc limit 1;")
    out = sh('sqlite3 %s "%s"' % (tmp, q))
    return out.stdout.strip()


def main():
    if not os.path.isdir(APP):
        print("ERROR app not installed")
        return 2

    sh("open " + APP)
    time.sleep(5)
    for _ in range(30):
        if sh("pgrep -x FreeMilk").stdout.strip():
            break
        time.sleep(1)
    else:
        print("ERROR FreeMilk never started")
        return 2
    print("APP_UP")

    geom = sh('osascript -e \'tell application "System Events" to tell process '
              '"FreeMilk" to return {position of window 1, size of window 1}\'')
    nums = []
    for tok in geom.stdout.replace(",", " ").split():
        try:
            nums.append(int(float(tok)))
        except ValueError:
            pass
    if len(nums) < 4:
        print("ERROR geometry", geom.stdout.strip()[:120], geom.stderr.strip()[:120])
        return 2
    wx, wy, ww, wh = nums[:4]
    print("GEOM", wx, wy, ww, wh)

    sh("open -a Safari about:blank")
    time.sleep(6)
    dbs = glob.glob(os.path.expanduser("~/Library/Safari/History.db"))
    if not dbs:
        sh('osascript -e \'tell application "Safari" to make new document\'')
        time.sleep(5)
        dbs = glob.glob(os.path.expanduser("~/Library/Safari/History.db"))
    if not dbs:
        print("ERROR no Safari history db")
        return 2
    print("SAFARI_DB", dbs[0])

    url = ""
    for attempt, frac in enumerate(FRACS, 1):
        sh('osascript -e \'tell application "FreeMilk" to activate\'')
        time.sleep(2)
        cx, cy = wx + ww // 2, wy + int(wh * frac)
        print("CLICK try=%d at=%d,%d" % (attempt, cx, cy))
        sh("cliclick c:%d,%d" % (cx, cy))
        time.sleep(9)
        url = read_history(dbs)
        if url:
            print("HIT frac=%s attempt=%d" % (frac, attempt))
            break
        sh('osascript -e \'tell application "FreeMilk" to activate\'')
        time.sleep(2)

    if not url:
        out = sh('sqlite3 %s "select url from history_items where url like '
                 "'%%accounts.google.com%%' order by id desc limit 1;\""
                 % os.path.join(tempfile.gettempdir(), "hist.db"))
        url = out.stdout.strip()
    if not url:
        print("ERROR no authorize url captured")
        return 2
    print("AUTHZ=" + url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
