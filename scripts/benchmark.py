"""Bounded sequential end-to-end benchmark using fictional, isolated demo cases."""
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import defaultdict


def main(base, frontend, samples=5):
    timings = defaultdict(list)

    def call(label, path, method="GET", body=None, token=None, idem=None):
        url = path if path.startswith("https://") else base + path
        headers = {"content-type": "application/json"}
        if token:
            headers["authorization"] = "Bearer " + token
        if idem:
            headers["idempotency-key"] = idem
        req = urllib.request.Request(url, headers=headers, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        except (TimeoutError, OSError):
            status, raw = 0, b"{}"
        timings[label].append({"status": status, "ms": round((time.perf_counter() - start) * 1000, 1),
                               "bytes": len(raw)})
        return json.loads(raw) if raw.startswith(b"{") else {}

    volunteer = call("session", "/sessions", "POST")["token"]
    caretaker = call("caretaker session", "/sessions/caretaker", "POST", token=volunteer)["token"]
    for _ in range(samples):
        call("frontend HTML", frontend)
        city = call("city", "/city")
        if city.get("shelters"):
            call("shelter", f"/shelters/{city['shelters'][0]['code']}")
        d = call("options", "/options", "POST", {"people": [{"category": "man"}],
                    "pickup": {"lat": 28.567, "lng": 77.210}}, volunteer)
        if not d.get("options"):
            continue
        option = d["options"][0]
        r = call("create", "/referrals", "POST", {"decision_id": d["decision_id"], "choice": 0,
                 "confirm_code": option["code"], "confirmed_suitability": True,
                 "confirmed_capacity": True}, volunteer, uuid.uuid4().hex)
        if not r.get("id"):
            continue
        rid = r["id"]
        call("referral read", f"/referrals/{rid}", token=volunteer)
        call("referral list", "/referrals", token=volunteer)
        call("caretaker list", "/caretaker/referrals", token=caretaker)
        call("decline", f"/caretaker/referrals/{rid}/decline", "POST", {"reason": "full"}, caretaker)
    for label, rows in timings.items():
        print(json.dumps({"endpoint": label, "n": len(rows), "median_ms": statistics.median(r["ms"] for r in rows),
                          "min_ms": min(r["ms"] for r in rows), "max_ms": max(r["ms"] for r in rows),
                          "rows": rows}))


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"), sys.argv[2], min(5, int(sys.argv[3])) if len(sys.argv) > 3 else 5)
