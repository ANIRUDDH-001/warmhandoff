"""Exercise the real allocation HTTP handler over a local JSON-lines bridge."""

import json
import os
import sys
from datetime import datetime
from time import perf_counter_ns

from phase3a_fixture import ROOT

sys.path.insert(0, str(ROOT / "backend" / "src"))
from warmhandoff import api, auth

SNAP = json.loads((ROOT / "backend/eval/data/20261217T1809-9e6331.json").read_bytes())
os.environ["SESSION_KEY"] = "offline-browser-fixture-" * 2
api.current_snapshot = lambda now: SNAP
api.ingest_status = lambda: None
api.take_quota = lambda *args: None
TOKEN = auth.issue("ws_allocation_fixture", "volunteer")


def response(path, body=None):
    if path == "/sessions":
        return {"statusCode": 201, "body": json.dumps({"token": TOKEN, "workspace": "ws_allocation_fixture"})}
    return api.handler({
        "rawPath": path, "requestContext": {"http": {"method": "GET" if body is None else "POST"},
                                           "requestId": "fixture-allocation"},
        "headers": {"authorization": f"Bearer {TOKEN}"}, "body": json.dumps(body) if body is not None else None,
    }, None)


def benchmark():
    from statistics import median

    people = [{"category": "woman", "needs": {"wheelchair": "no", "deaddiction": "no", "unwell": "no"}}]
    body = {"mode": "assess", "groups": [{"id": f"g{i+1}", "landmark": "kashmere", "people": people}
                                        for i in range(5)],
            "candidates": [{"code": code, "places": 8} for code in ("191", "202", "018", "242", "098", "094", "831", "854")]}
    assert {c["code"] for c in body["candidates"]} <= {s["code"] for s in SNAP["shelters"]}
    calculate = {**body, "mode": "calculate", "objective": "groups",
                 "confirmations": [], "snapshot_id": SNAP["snapshot_id"]}
    for payload in (body, calculate):
        times = []
        for _ in range(101):
            start = perf_counter_ns()
            result = response("/allocation/explore", payload)
            times.append((perf_counter_ns() - start) / 1e6)
            assert result["statusCode"] == 200
        times = sorted(times[1:])
        print(json.dumps({"mode": payload["mode"], "samples": 100, "median_ms": median(times),
                          "p95_ms": times[94], "max_ms": times[-1], "bytes": len(result["body"].encode()),
                          "fixture_fetched_at": datetime.fromisoformat(SNAP["fetched_at"]).isoformat()}))


if __name__ == "__main__":
    if "--benchmark" in sys.argv:
        benchmark()
    else:
        for line in sys.stdin:
            print(json.dumps(response(**json.loads(line))), flush=True)
