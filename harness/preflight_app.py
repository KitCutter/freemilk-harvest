"""Does the DMG's app actually need the harvest harness at all?

FreeMilk is a Mac Catalyst app (UIDeviceFamily 6, DTPlatformName macosx,
Mac Catalyst Team Direct profile, 0 provisioned devices). That means it
runs as a normal signed macOS app on stock macOS — no provisioning
profile per device, no free-Apple-ID re-signing. The only thing the
harvest needed was a macOS host.

This script is the preflight: what the runner must satisfy, what the
app touches, and what the check-in path can be now that tmate is gone.
"""
import json
import plistlib
import pathlib
import re
import urllib.request

APP = pathlib.Path(r"C:/Users/Admin/AppData/Local/hermes/cache/scratch/fmharvest/x/FreeMilk/FreeMilk.app")
BIN = APP / "Contents/MacOS/FreeMilk"
data = BIN.read_bytes()

def plist():
    return plistlib.load(open(APP / "Contents/Info.plist", "rb"))

info = plist()
print("== app ==")
for k in ("CFBundleIdentifier", "CFBundleShortVersionString", "CFBundleVersion",
          "LSMinimumSystemVersion", "DTPlatformName", "DTPlatformVersion", "UIDeviceFamily"):
    print(f"  {k} = {info.get(k)}")

print("\n== keychain items the app writes ==")
for m in sorted({x.decode() for x in re.findall(rb"com\.neelmakhecha\.[A-Za-z0-9_.]+", data)}):
    print("  ", m)

print("\n== hosts / endpoints hardcoded in the binary ==")
for pat in (rb"[a-z0-9.\-]+\.milq\.ai", rb"[a-z0-9.\-]+freemilk\.ai", rb"[a-z0-9.\-]+trygravity\.ai"):
    for s in sorted({x.decode() for x in re.findall(pat, data)}):
        print("  ", s)

print("\n== DeviceCheck / attestation symbols present ==")
for n in (b"DCDevice", b"generateTokenWithCompletionHandler", b"generateKeyWithCompletionHandler",
          b"DeviceCheck", b"attestation", b"8006", b"attest"):
    print(f"  {n.decode():34} {data.count(n)}")

print("\n== runner requirement ==")
print("  LSMinimumSystemVersion:", info.get("LSMinimumSystemVersion"))
print("  DTPlatformVersion (built with SDK):", info.get("DTPlatformVersion"))
print("  -> macos-latest / macos-26 image must be >= macOS 26.x")

# GitHub's current macos-latest mapping
req = urllib.request.Request(
    "https://raw.githubusercontent.com/actions/runner-images/main/images/macos/macos-26-arm64-Readme.md",
    headers={"User-Agent": "hermes"})
txt = urllib.request.urlopen(req, timeout=30).read().decode()
m = re.search(r"- OS Version: (.+)", txt)
print("  macos-26 image OS:", m.group(1) if m else "?")