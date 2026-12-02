"""Exercise the real harness/remote_shell.py against a mock GitHub issues API.

Proves the check-in channel the repo actually relies on (issue comments in
both directions) without touching a live repository. Only the API base URL
is swapped; the harness logic runs unmodified apart from that.

`shot` needs macOS `screencapture`/`sips`; on any other host it is reported
as not-exercised rather than counted as a pass.
"""
import base64
import json
import os
import platform
import pathlib
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "harness" / "remote_shell.py"
WORK = pathlib.Path(r"C:/Users/Admin/AppData/Local/hermes/cache/scratch/fmharvest/shelltest")
WORK.mkdir(parents=True, exist_ok=True)

COMMENTS = []
LOCK = threading.Lock()


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        with LOCK:
            self._json(list(COMMENTS))

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        with LOCK:
            COMMENTS.append({"id": len(COMMENTS) + 1, "body": body.get("body", "")})
        self._json({"id": len(COMMENTS)}, 201)


srv = HTTPServer(("127.0.0.1", 0), Mock)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

src = SRC.read_text(encoding="utf-8")
patched = src.replace('API = "https://api.github.com"', 'API = "http://127.0.0.1:%d"' % port)
assert patched != src, "API base not found — harness changed"
script = WORK / "remote_shell_mock.py"
script.write_text(patched, encoding="utf-8")

shim = (
    "import os, runpy\n"
    "_info = __import__('platform').uname()\n"
    "if not hasattr(os, 'uname'):\n"
    "    os.uname = lambda: _info\n"
    "runpy.run_path(%r, run_name='__main__')\n" % str(script)
)
shim_path = WORK / "run_shim.py"
shim_path.write_text(shim, encoding="utf-8")

env = dict(os.environ, GH_TOKEN="mock-token", GITHUB_REPOSITORY="mock/repo")
proc = subprocess.Popen([sys.executable, "-u", str(shim_path)], cwd=str(WORK), env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

check = {}


def post(body):
    with LOCK:
        COMMENTS.append({"id": len(COMMENTS) + 1, "body": body})


def wait(pred, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        with LOCK:
            for c in COMMENTS:
                if pred(c["body"]):
                    return c["body"]
        time.sleep(0.4)
    return None


boot = wait(lambda b: b.startswith("runner ready:"))
print("== 1. runner boot post ==")
print(boot)
check["boot"] = boot is not None

post("!b64:" + base64.b64encode(b"echo hello-from-runner").decode())
out = wait(lambda b: b.startswith("$ echo hello-from-runner") and "hello-from-runner" in b)
print("\n== 2. base64 command round-trip ==")
print(out)
check["b64"] = out is not None

post("!echo plain-text-command-ran")
out2 = wait(lambda b: b.startswith("$ echo plain-text") and "plain-text-command-ran" in b)
print("\n== 3. plain command round-trip ==")
print(out2)
check["plain"] = out2 is not None

post("!uname -s")
out3 = wait(lambda b: b.startswith("$ uname -s") and "(no output)" not in b)
print("\n== 4. non-trivial shell command ==")
print(out3)
check["uname"] = out3 is not None

is_mac = platform.system() == "Darwin"
if is_mac:
    post("!shot")
    shot = wait(lambda b: b.startswith("shot:"))
    print("\n== 5. 'shot' special command ==")
    print(shot)
    check["shot"] = shot is not None
else:
    print("\n== 5. 'shot' special command ==")
    print("SKIPPED — needs macOS screencapture/sips; host is " + platform.system())

proc.terminate()
try:
    tail, _ = proc.communicate(timeout=10)
except subprocess.TimeoutExpired:
    proc.kill()
    tail, _ = proc.communicate()

print("\n== harness process output (tail) ==")
print("\n".join((tail or "").strip().splitlines()[-3:]) or "<empty>")

print("\n== verdict ==")
for k, v in check.items():
    print(f"  {k:6} {'PASS' if v else 'FAIL'}")
ok = all(check.values())
print("\n" + ("PASS — comment channel round-trips" if ok else "FAIL"))
print("comments exchanged:", len(COMMENTS))
sys.exit(0 if ok else 1)