import socket, urllib.request, ssl, json

print("== DNS ==")
for h in ("tmate.io", "nyc1.tmate.io", "github.com"):
    try:
        print(f"  {h:16} -> {socket.gethostbyname_ex(h)[2]}")
    except Exception as e:
        print(f"  {h:16} -> {type(e).__name__}: {e}")

print("\n== TCP 443 ==")
for h in ("tmate.io", "github.com", "updates.freemilk.ai", "api.milq.ai"):
    try:
        s = socket.create_connection((h, 443), timeout=8)
        s.close()
        print(f"  {h:22} open")
    except Exception as e:
        print(f"  {h:22} {type(e).__name__}")

print("\n== HTTP HEAD tmate.io ==")
try:
    r = urllib.request.urlopen("https://tmate.io", timeout=10)
    print("  ", r.status, len(r.read()))
except Exception as e:
    print("  ", type(e).__name__, e)

# Third-party reachability check, so a local network block can't masquerade as the service being down
print("\n== independent reachability probe (r.jina.ai, Google DNS-over-HTTPS) ==")
try:
    req = urllib.request.Request(
        "https://dns.google/resolve?name=tmate.io&type=A",
        headers={"User-Agent": "hermes"})
    print("  DoH:", json.loads(urllib.request.urlopen(req, timeout=15).read()).get("Answer"))
except Exception as e:
    print("  DoH:", type(e).__name__, e)