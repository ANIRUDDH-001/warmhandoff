"""Live race test: N referrals compete for K places at one shelter; exactly K holds must win.

Usage: python scripts/race_test.py https://<api> [N] [K]
Creates data only in a fresh demo workspace (auto-deleted after 3 days).
"""
import json
import sys
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor


def call(base, method, path, body=None, token=None, idem=None):
    h = {"content-type": "application/json"}
    if token:
        h["authorization"] = f"Bearer {token}"
    if idem:
        h["idempotency-key"] = idem
    req = urllib.request.Request(base + path, method=method, headers=h,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main():
    base, n, k = sys.argv[1].rstrip("/"), int(sys.argv[2]) if len(sys.argv) > 2 else 8, int(sys.argv[3]) if len(sys.argv) > 3 else 3
    vol = call(base, "POST", "/sessions")[1]["token"]
    ct = call(base, "POST", "/sessions/caretaker", token=vol)[1]["token"]
    code = call(base, "GET", "/city")[1]["shelters"][0]["code"]
    intake = {"people": [{"category": "man", "needs": {}}], "pickup": {"lat": 28.65, "lng": 77.23}}
    rids = []
    for _ in range(n):
        s, r = call(base, "POST", "/referrals", {"intake": intake, "options": [{"code": code, "eta_s": 600}], "choice": 0},
                    vol, idem=uuid.uuid4().hex)
        assert s == 201, r
        rids.append(r["id"])
    assert call(base, "PUT", f"/caretaker/places/{code}", {"free": k}, ct)[0] == 200
    with ThreadPoolExecutor(max_workers=n) as ex:
        results = list(ex.map(lambda rid: call(base, "POST", f"/caretaker/referrals/{rid}/confirm", {"hold_minutes": 5}, ct), rids))
    held = sum(1 for s, _ in results if s == 200)
    conflicts = sum(1 for s, _ in results if s == 409)
    print(f"{n} requests for {k} places at {code}: held={held} conflicts={conflicts} other={n - held - conflicts}")
    for rid in rids:  # release anything still open
        call(base, "POST", f"/referrals/{rid}/cancel", {}, vol)
    sys.exit(0 if held == k and conflicts == n - k else 1)


if __name__ == "__main__":
    main()
