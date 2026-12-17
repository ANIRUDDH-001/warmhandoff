"""Live race tests against a deployed API.

1. Same idempotency key: 20 parallel creates with one key must make exactly one referral.
2. Holds: N referrals compete for K places at one shelter; exactly K holds must win.
3. Stale place count: re-sending an old pool version after the holds is refused.

Usage: python scripts/race_test.py https://<api> [N] [K]
Creates data only in a fresh demo workspace (auto-deleted after 3 days).
"""
import json
import sys
import time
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
    base = sys.argv[1].rstrip("/")
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    k = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    vol = call(base, "POST", "/sessions")[1]["token"]
    ct = call(base, "POST", "/sessions/caretaker", token=vol)[1]["token"]

    intake = {"people": [{"category": "man", "needs": {}}], "pickup": {"lat": 28.65, "lng": 77.23}}
    s, d = call(base, "POST", "/options", intake, vol)
    assert s == 200 and d["options"], d
    code = d["options"][0]["code"]
    body = {"decision_id": d["decision_id"], "choice": 0, "confirmed_suitability": True}

    key = uuid.uuid4().hex
    throttled = []

    def create_with_retry(_):  # the app retries 5xx with the same key; do the same
        for attempt in range(4):
            st, r = call(base, "POST", "/referrals", body, vol, idem=key)
            if st < 500:
                return st, r
            throttled.append(st)  # account concurrency is 10, so cold bursts can 503
            time.sleep(0.5 * (attempt + 1))
        return st, r

    with ThreadPoolExecutor(max_workers=20) as ex:
        same = list(ex.map(create_with_retry, range(20)))
    ids = {r.get("id") for st, r in same if st in (200, 201)}
    bad = [st for st, _ in same if st not in (200, 201)]
    print(f"20 parallel creates with one key: referrals={len(ids)} non-2xx after retry={bad} (5xx retried: {len(throttled)})")
    ok_same = len(ids) == 1 and not bad

    rids = list(ids)
    for _ in range(n - 1):
        st, r = call(base, "POST", "/referrals", body, vol, idem=uuid.uuid4().hex)
        assert st == 201, r
        rids.append(r["id"])
    st, p = call(base, "PUT", f"/caretaker/places/{code}", {"free": k}, ct)
    assert st == 200, p
    seen = p["pool"]["version"]
    with ThreadPoolExecutor(max_workers=n) as ex:
        results = list(ex.map(lambda rid: call(base, "POST", f"/caretaker/referrals/{rid}/confirm", {"hold_minutes": 5}, ct), rids))
    held = sum(1 for st, _ in results if st == 200)
    conflicts = sum(1 for st, _ in results if st == 409)
    print(f"{n} requests for {k} places at {code}: held={held} conflicts={conflicts} other={n - held - conflicts}")
    ok_holds = held == k and conflicts == n - k

    st, r = call(base, "PUT", f"/caretaker/places/{code}", {"free": k, "version": seen}, ct)
    print(f"stale pool version re-sent after the holds: {st} {r.get('error', {}).get('code')}")
    ok_stale = st == 409

    for rid in rids:  # release anything still open
        call(base, "POST", f"/referrals/{rid}/cancel", {}, vol)
    pools = call(base, "GET", "/caretaker/referrals", token=ct)[1].get("pools", [])
    print("pool after cancelling (free, held, available):", [(x["free"], x["held"], x["available"]) for x in pools if x["code"] == code])
    sys.exit(0 if ok_same and ok_holds and ok_stale else 1)


if __name__ == "__main__":
    main()
