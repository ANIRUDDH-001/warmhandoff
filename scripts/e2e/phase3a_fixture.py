"""Build loopback browser responses with the real handler and an archived snapshot."""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))


def payloads():
    from warmhandoff import api

    fixture = ROOT / "backend" / "eval" / "data" / "20261217T1809-9e6331.json"
    snapshot = json.loads(fixture.read_bytes())
    # Pin the happy path to the archive; the browser switches on stale status independently.
    api.time.time = lambda: datetime.fromisoformat(snapshot["fetched_at"]).timestamp()
    api.current_snapshot = lambda now: snapshot
    api.ingest_status = lambda: None
    responses = {}
    for path in ("/insights", "/city"):
        response = api.handler({"rawPath": path, "requestContext": {"http": {"method": "GET"}}}, None)
        assert response["statusCode"] == 200
        responses[path] = json.loads(response["body"])
    return responses


if __name__ == "__main__":
    print(json.dumps(payloads()))
