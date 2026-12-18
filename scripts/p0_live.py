"""Live P0 checks against the deployed API (replaces scripts/race_test.py).

Runs in fresh demo workspaces (TTL-deleted after 3 days), never forces ingestion.
Counts every HTTP attempt, client retries after 429/503, and logical outcomes separately.

Usage: python scripts/p0_live.py https://<api>
"""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

ATTEMPTS = Counter()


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
            ATTEMPTS[r.status] += 1
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        ATTEMPTS[e.code] += 1
        return e.code, json.loads(e.read() or b"{}")


def with_retry(fn, tries=8):
    """Retry only throttling (429) and busy (503); report how many retries were needed."""
    retries = 0
    for i in range(tries):
        code, body = fn()
        if code not in (429, 503):
            return code, body, retries
        retries += 1
        time.sleep(0.25 * 2 ** min(i, 4))
    return code, body, retries


def body_for(d, i):
    o = d["options"][i]
    return {"decision_id": d["decision_id"], "choice": i, "confirm_code": o["code"],
            "confirmed_suitability": o["suitability"]["verdict"] == "unknown",
            "confirmed_capacity": o["needs_capacity_confirmation"]}


def main():
    base = sys.argv[1].rstrip("/")
    results = {}
    vol = call(base, "POST", "/sessions")[1]["token"]
    ct = call(base, "POST", "/sessions/caretaker", token=vol)[1]["token"]
    code, d = call(base, "POST", "/options", {"people": [{"category": "man"}],
                                              "pickup": {"lat": 28.5672, "lng": 77.2100}}, vol)
    assert code == 200, d
    results["options"] = {"outcome": d["outcome"], "n": len(d["options"]), "policy_version": d.get("policy_version"),
                          "first_needs_capacity_confirmation": d["options"][0]["needs_capacity_confirmation"] if d["options"] else None}
    if not d["options"]:
        print(json.dumps({"abort": "no options from live data", **results}, indent=1))
        return

    # 1. twenty concurrent creates with one key
    key = "p0-" + uuid.uuid4().hex[:12]
    good = body_for(d, 0)
    with ThreadPoolExecutor(5) as ex:
        outs = list(ex.map(lambda _: with_retry(lambda: call(base, "POST", "/referrals", good, vol, key)), range(20)))
    ids = {b.get("id") for c, b, _ in outs if c in (200, 201)}
    results["same_key_x20"] = {"final_status": dict(Counter(c for c, _, _ in outs)),
                               "retries_after_429_or_503": sum(r for _, _, r in outs), "distinct_referrals": len(ids)}
    rid = next(iter(ids))
    code, lst = call(base, "GET", "/referrals", token=vol)
    results["same_key_x20"]["referrals_in_workspace"] = len(lst["referrals"])
    ev = call(base, "GET", f"/referrals/{rid}", token=vol)[1]["events"]
    results["same_key_x20"]["requested_events"] = sum(1 for e in ev if e["type"] == "requested")

    # 2. same key, changed request -> conflict; same key, same request -> original
    c1, b1 = call(base, "POST", "/referrals", {**good, "choice": 1 if len(d["options"]) > 1 else 0,
                                                "confirm_code": "000"}, vol, key)
    c2, b2 = call(base, "POST", "/referrals", good, vol, key)
    results["mutated_payload"] = {"status": c1, "code": b1.get("error", {}).get("code")}
    results["replay"] = {"status": c2, "same_id": b2.get("id") == rid}

    # 3. one recommendation, second key -> decision_used
    c3, b3 = call(base, "POST", "/referrals", good, vol, "p0-" + uuid.uuid4().hex[:12])
    results["second_key_same_decision"] = {"status": c3, "code": b3.get("error", {}).get("code")}

    # 4. input validation and forged fields
    probes = {
        "bool_choice": call(base, "POST", "/referrals", {**good, "choice": True}, vol, "p0-" + uuid.uuid4().hex[:12]),
        "forged_options": call(base, "POST", "/referrals", {**good, "options": [{"code": "018"}]}, vol, "p0-" + uuid.uuid4().hex[:12]),
        "places_without_version": call(base, "PUT", f"/caretaker/places/{good['confirm_code']}", {"free": 3}, ct),
        "places_unknown_shelter": call(base, "PUT", "/caretaker/places/ZZZ", {"free": 3, "version": 0}, ct),
        "places_over_capacity": call(base, "PUT", f"/caretaker/places/{good['confirm_code']}", {"free": 100000, "version": 0}, ct),
        "free_text_decline": call(base, "POST", f"/caretaker/referrals/{rid}/decline", {"reason": "call 98100 00000"}, ct),
        "other_workspace_read": call(base, "GET", f"/referrals/{rid}", token=call(base, "POST", "/sessions")[1]["token"]),
    }
    results["validation"] = {k: [c, b.get("error", {}).get("code")] for k, (c, b) in probes.items()}

    # 5. capacity: version captured, stale edit refused, hold, double hold refused
    code, p = call(base, "PUT", f"/caretaker/places/{good['confirm_code']}", {"free": 2, "version": 0}, ct)
    stale = call(base, "PUT", f"/caretaker/places/{good['confirm_code']}", {"free": 5, "version": 0}, ct)
    h1 = call(base, "POST", f"/caretaker/referrals/{rid}/confirm", {"hold_minutes": 5}, ct)
    h2 = call(base, "POST", f"/caretaker/referrals/{rid}/confirm", {"hold_minutes": 5}, ct)
    pools = {x["code"]: x for x in call(base, "GET", "/caretaker/referrals", token=ct)[1]["pools"]}
    pool = pools.get(good["confirm_code"], {})
    results["capacity"] = {"first_save": code, "stale_save": [stale[0], stale[1].get("error", {}).get("code")],
                           "hold": [h1[0], h1[1].get("state")], "second_hold": [h2[0], h2[1].get("error", {}).get("code")],
                           "pool": {k: pool.get(k) for k in ("free", "held", "available", "version")}}
    # 6. hold race on real DynamoDB: N referrals (one search each, D-49) compete for K places at one shelter
    n, k = 5, 2
    vol2 = call(base, "POST", "/sessions")[1]["token"]
    ct2 = call(base, "POST", "/sessions/caretaker", token=vol2)[1]["token"]
    rids, code0 = [], None
    for _ in range(n):
        _, dd = call(base, "POST", "/options", {"people": [{"category": "man"}], "pickup": {"lat": 28.5672, "lng": 77.2100}}, vol2)
        b0 = body_for(dd, 0)
        code0 = code0 or b0["confirm_code"]
        if b0["confirm_code"] != code0:
            continue
        c, r = with_retry(lambda: call(base, "POST", "/referrals", b0, vol2, "p0-" + uuid.uuid4().hex[:12]))[:2]
        if c == 201:
            rids.append(r["id"])
    call(base, "PUT", f"/caretaker/places/{code0}", {"free": k, "version": 0}, ct2)
    with ThreadPoolExecutor(n) as ex:
        holds = list(ex.map(lambda rid: with_retry(lambda: call(base, "POST", f"/caretaker/referrals/{rid}/confirm",
                                                                   {"hold_minutes": 5}, ct2)), rids))
    pool2 = {x["code"]: x for x in call(base, "GET", "/caretaker/referrals", token=ct2)[1]["pools"]}.get(code0, {})
    results["hold_race"] = {"referrals": len(rids), "places": k, "held_ok": sum(1 for c, _, _ in holds if c == 200),
                            "refused": dict(Counter(b.get("error", {}).get("code") for c, b, _ in holds if c != 200)),
                            "retries": sum(r for _, _, r in holds),
                            "pool": {x: pool2.get(x) for x in ("free", "held", "available")}}
    for token, ids in ((vol, [rid]), (vol2, rids)):
        for referral_id in ids:
            with_retry(lambda: call(base, "POST", f"/referrals/{referral_id}/cancel", {}, token))
    print(json.dumps({"api": base, "results": results, "http_attempts": dict(ATTEMPTS)}, indent=1))


if __name__ == "__main__":
    main()
