"""Click FreeMilk's "Sign in with Google" and capture the authorize URL.

The app hands the OAuth flow to Safari via a custom URL scheme, so the
authorize URL never appears on argv or in a log. Reading Safari's history
database recovers it without needing Automation (TCC) permission.

Prints the URL on stdout, prefixed with AUTHZ= so the caller can parse it.
"""
import glob
import os
import sqlite3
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
    # Two sign-in buttons stacked at the bottom of the window. The fraction was
    # measured from a screenshot of a 420x600 window at (0,31), where the
    # Google centre sat at y=504 -> (504-31)/600 = 0.788.
    fracs = (0.788, 0.735, 0.84, 0.70, 0.86)

    # Safari only creates History.db after it has run once. Warm it up so the
    # db exists before we depend on reading it.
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

    # Coordinate clicking on a Catalyst window is fragile: the layout shifts
    # between builds and a miss is silent. The Accessibility tree is stable,
    # and System Events already has permission (window geometry works), so
    # press the button by name instead and fall back to coordinates only if
    # the tree yields nothing.
    ax_script = r'''
on run
  tell application "System Events"
    tell process "FreeMilk"
      set out to ""
      try
        repeat with e in (entire contents of window 1)
          try
            set r to (role of e) as string
            if r is "AXButton" then
              set nm to ""
              try
                set nm to (name of e) as string
              end try
              if nm is "" then try
                set nm to (value of attribute "AXDescription" of e) as string
              end try
              set out to out & "[" & nm & "]" & linefeed
            end if
          end try
        end repeat
      end try
      log out
      repeat with e in (entire contents of window 1)
        try
          if (role of e) as string is "AXButton" then
            set nm to ""
            try
              set nm to (name of e) as string
            end try
            set low to do shell script "echo " & quoted form of nm & " | tr A-Z a-z"
            if low contains "google" or low contains "sign" or low contains "continue" or low contains "log" then
              perform action "AXPress" of e
              return "PRESSED " & nm
            end if
          end if
        end try
      end repeat
    end tell
  end tell
  return "NO_MATCH"
end run
'''
    with open("/tmp/axpress.applescript", "w") as fh:
        fh.write(ax_script)

    ax = sh('osascript /tmp/axpress.applescript')
    print("AX_OUT", ax.stdout.strip().replace("\n", " | ")[:600])
    print("AX_ERR", ax.stderr.strip().replace("\n", " | ")[:300])

    if ax.stdout.strip().startswith("PRESSED"):
        time.sleep(14)
        sh("screencapture -x /tmp/pre-ax.png")
        tmp = os.path.join(tempfile.gettempdir(), "hist.db")
        for suffix in ("", "-wal", "-shm"):
            src = dbs[0] + suffix
            if os.path.exists(src):
                shutil_copy(src, tmp + suffix)
        try:
            con = sqlite3.connect(tmp)
            row = con.execute(
                "SELECT url FROM history_items WHERE url LIKE ? "
                "ORDER BY id DESC LIMIT 1",
                ("%accounts.google.com%client_id=%",)).fetchone()
            con.close()
            if row and row[0]:
                url = row[0]
                print("HIT_AX", url[:80])
        except Exception as exc:
            print("AX db error", type(exc).__name__)

    for attempt, frac in enumerate(fracs, 1):
        if url:
            break
        click_x = wx + ww // 2
        click_y = wy + int(wh * frac)
        print("CLICK try=%d at=%d,%d" % (attempt, click_x, click_y))

        # cliclick clicks at absolute coordinates: whatever window is frontmost
        # receives it, and Safari comes to the front on its own. Re-assert the
        # app before every attempt, and do not kill Safari -- killing it is
        # what made the click land on nothing.
        sh('osascript -e \'tell application "FreeMilk" to activate\'')
        time.sleep(2)
        sh("screencapture -x /tmp/pre-%d.png" % attempt)
        sh("cliclick c:%d,%d" % (click_x, click_y))
        time.sleep(14)
        sh("screencapture -x /tmp/post-%d.png" % attempt)

        # Safari keeps the db locked while running; copy before reading.
        tmp = os.path.join(tempfile.gettempdir(), "hist.db")
        for suffix in ("", "-wal", "-shm"):
            src = dbs[0] + suffix
            if os.path.exists(src):
                shutil_copy(src, tmp + suffix)

        q = ("select url from history_items where url like "
             "'%oauth2/v2/auth%' order by id desc limit 1;")
        out = sh('sqlite3 %s "%s"' % (tmp, q))
        url = out.stdout.strip()
        if url:
            print("HIT frac=%s attempt=%d" % (frac, attempt))
            break
        # nothing yet: bring the app forward again before the next try
        sh('osascript -e \'tell application "FreeMilk" to activate\'')
        time.sleep(2)

    if not url:
        q2 = ("select url from history_items where url like "
              "'%accounts.google.com%' order by id desc limit 1;")
        tmp = os.path.join(tempfile.gettempdir(), "hist.db")
        out = sh('sqlite3 %s "%s"' % (tmp, q2))
        url = out.stdout.strip()
    if not url:
        print("ERROR no authorize url captured")
        return 2

    print("AUTHZ=" + url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
