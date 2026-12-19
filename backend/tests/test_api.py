"""End-to-end through the Lambda handlers on moto: ingest → publish → API → referral."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

FIXTURE = Path(__file__).parent / "fixtures" / "occupancy-2026-12-17.sanitised.html"
FETCH_TIME = datetime(2026, 12, 17, 8, 30, tzinfo=timezone.utc).timestamp()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TABLE", "t")
    monkeypatch.setenv("BUCKET", "wh-test-bucket")
    monkeypatch.setenv("SESSION_KEY", "k" * 32)
    monkeypatch.setenv("ROUTING", "straight")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-2")
    with mock_aws():
        ddb = boto3.client("dynamodb")
        ddb.create_table(
            TableName="t", BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        )
        boto3.client("s3").create_bucket(Bucket="wh-test-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-southeast-2"})
        from warmhandoff import api, auth

        api._clients.clear()
        api._snap.update({"checked": 0.0, "id": None, "data": None})
        auth._key_cache = None
        yield api


def publish(now=FETCH_TIME, html=None, force=False):
    from warmhandoff.ingest.pipeline import Publisher, run

    pub = Publisher(boto3.client("s3"), boto3.client("dynamodb"), "wh-test-bucket", "t")
    return run(pub, fetcher=lambda: html or FIXTURE.read_text(encoding="utf-8"), now=now, force=force)


def call(api, method, path, body=None, token=None, headers=None, now=None, monkeypatch=None, query=None):
    h = dict(headers or {})
    if token:
        h["Authorization"] = f"Bearer {token}"
    event = {"rawPath": path, "requestContext": {"http": {"method": method}}, "headers": h,
             "body": json.dumps(body) if body is not None else None, "queryStringParameters": query}
    r = api.handler(event, None)
    return r["statusCode"], json.loads(r["body"])


def test_workspace_pagination_is_scoped_and_complete(env):
    from warmhandoff import auth
    from warmhandoff.referrals import _dump

    token = _session(env)
    ws = auth.verify(token, "volunteer").workspace
    table = env.store()
    for i in range(120):
        rid = f"ref_{i:06}"
        table.client.put_item(TableName=table.table, Item=_dump({
            "pk": f"WS#{ws}", "sk": f"REF#{rid}", "id": rid, "state": "ARRIVED", "created_at": i,
        }))
    ids = []
    cursor = None
    for expected in (50, 50, 20):
        query = {"limit": "50", **({"cursor": cursor} if cursor else {})}
        status, page = call(env, "GET", "/referrals", token=token, query=query)
        assert status == 200 and len(page["referrals"]) == expected
        ids.extend(r["id"] for r in page["referrals"])
        cursor = page["next_cursor"]
        if cursor:
            assert call(env, "GET", "/referrals", token=_session(env), query={"cursor": cursor})[0] == 400
    assert cursor is None and len(set(ids)) == 120
    assert call(env, "GET", "/referrals", token=token, query={"cursor": "garbage"})[0] == 400


def test_quota_window_is_atomic_and_recovers(env):
    now = 1_800_000_000
    for _ in range(10):
        env.take_quota("options", now, "ws_test")
    with pytest.raises(env.ApiError) as err:
        env.take_quota("options", now, "ws_test")
    assert err.value.status == 429 and err.value.retry_after == 60
    env.take_quota("options", now + 60, "ws_test")


def test_quota_concurrent_requests_cannot_overshoot(env, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from test_p0 import Atomic
    from warmhandoff.referrals import Store

    st = Store(Atomic(env.store().client), "t")
    monkeypatch.setattr(env, "store", lambda: st)
    now = 1_800_000_000

    def take(_):
        try:
            env.take_quota("options", now, "ws_test")
            return 200
        except env.ApiError as e:
            return e.status

    with ThreadPoolExecutor(max_workers=5) as workers:
        statuses = list(workers.map(take, range(12)))
    assert statuses.count(200) == 10 and statuses.count(429) == 2


def test_public_unchanged_response_is_conditional(env):
    publish()
    event = {"rawPath": "/city", "requestContext": {"http": {"method": "GET"}}}
    first = env.handler(event, None)
    assert first["statusCode"] == 200 and first["headers"]["cache-control"].startswith("public")
    second = env.handler({**event, "headers": {"if-none-match": first["headers"]["etag"]}}, None)
    assert second["statusCode"] == 304 and not second["body"]


def test_insights_read_path_cache_and_snapshot_replacement(env, monkeypatch):
    from test_history import archived_snapshot

    from warmhandoff.ingest.sanitise import find_phone_numbers

    s3 = boto3.client("s3")
    ddb = boto3.client("dynamodb")
    old = json.loads((Path(__file__).resolve().parents[1] / "eval/data/20261217T1507-510bd2.json").read_bytes())
    new = archived_snapshot()

    def point_at(snapshot):
        sid = snapshot["snapshot_id"]
        s3.put_object(Bucket="wh-test-bucket", Key=f"snapshots/{sid}.json", Body=json.dumps(snapshot).encode())
        ddb.put_item(TableName="t", Item={"pk": {"S": "CURRENT"}, "sk": {"S": "SNAPSHOT"}, "snapshot_id": {"S": sid}})

    clock = datetime(2026, 12, 17, 13, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(env.time, "time", lambda: clock)
    calculate = env.analyze
    calls = []

    def measure(snap):
        calls.append(snap["snapshot_id"])
        return calculate(snap)

    monkeypatch.setattr(env, "analyze", measure)
    event = {"rawPath": "/insights", "requestContext": {"requestId": "local-insights", "http": {"method": "GET"}}}
    missing = env.handler(event, None)
    assert missing["statusCode"] == 503
    assert missing["headers"]["cache-control"] == "no-store"
    err = json.loads(missing["body"])["error"]
    assert err["code"] == "no_data" and err["request_id"] == "local-insights"

    point_at(old)
    first = env.handler(event, None)
    initial = json.loads(first["body"])
    assert first["statusCode"] == 200 and first["headers"]["x-request-id"] == "local-insights"
    assert first["headers"]["cache-control"] == "public, max-age=60, must-revalidate"
    conditional = {**event, "headers": {"If-None-Match": first["headers"]["etag"]}}
    assert env.handler(conditional, None)["statusCode"] == 304
    assert initial["schema_version"] == 1 and not initial["stale"]
    assert initial["snapshot_id"] == old["snapshot_id"] and initial["window"] == old["nights"]
    assert initial["nightly"][-1]["reporting"] == 240
    assert initial["source"] == old["source"]
    assert initial["page_generated_at"] == old["page_generated_at"] and initial["fetched_at"] == old["fetched_at"]
    assert len(initial["proximity"]["comparisons"]) == 30

    point_at(new)
    assert env.handler(conditional, None)["statusCode"] == 304
    clock += 61
    before = ddb.scan(TableName="t")["Items"]
    objects = s3.list_objects_v2(Bucket="wh-test-bucket")["Contents"]
    second = env.handler(conditional, None)
    replacement = json.loads(second["body"])
    assert second["statusCode"] == 200 and second["headers"]["etag"] != first["headers"]["etag"]
    assert replacement["snapshot_id"] == new["snapshot_id"]
    assert replacement["window"] == initial["window"]
    assert replacement["nightly"][-1]["reporting"] == 245
    assert replacement["nightly"][-1]["occupied"] == 6165
    assert len(replacement["directory"]) == 382 and len(second["body"].encode()) < 300_000
    assert not find_phone_numbers(second["body"])
    assert set(replacement["directory"][0]).isdisjoint({"labels", "nsid", "warnings", "session", "pickup"})
    assert ddb.scan(TableName="t")["Items"] == before
    assert s3.list_objects_v2(Bucket="wh-test-bucket")["Contents"] == objects
    assert calls == [old["snapshot_id"], new["snapshot_id"]]

    ddb.put_item(TableName="t", Item={
        "pk": {"S": "INGEST"}, "sk": {"S": "LAST"}, "ok": {"BOOL": False},
        "at": {"N": str(int(clock))}, "message": {"S": "Upstream details hidden"},
    })
    clock += 3 * 86400
    stale = env.handler({**event, "headers": {"If-None-Match": second["headers"]["etag"]}}, None)
    assert stale["statusCode"] == 200
    historical = json.loads(stale["body"])
    assert historical["stale"] and historical["snapshot_id"] == new["snapshot_id"]
    assert historical["ingest"]["ok"] is False and "Upstream details hidden" not in stale["body"]
    assert calls == [old["snapshot_id"], new["snapshot_id"]]


def test_search_again_lineage_expires_and_is_bound_to_intake(env):
    from warmhandoff.referrals import NotFound

    now = 1_800_000_000
    intake = env.parse_intake({"people": [{"category": "man"}], "pickup": {"lat": 28.6, "lng": 77.2}})
    # now = 15 Jan 2027 08:00 UTC (13:30 IST). The decision ranked against the night of 14 Jan.
    def snap(sid, nights):
        return {"snapshot_id": sid, "fetched_at": "2027-01-15T07:00:00+00:00", "shelters": [
            {"code": "018", "name": "one", "type": "x", "capacity": 10, "lat": None, "lng": None,
             "nights": [{"night": n, "count": c, "reported_at": t} for n, c, t in nights]}]}
    filed = [("2027-01-14", 5, "2027-01-15T01:00:00+05:30")]
    same = snap("fixture", filed)
    st = env.store()
    options = [{"code": "018", "name": "one", "suitability": "yes", "evidence_group": 0},
               {"code": "098", "name": "two", "suitability": "yes", "evidence_group": 0}]
    r = st.create("ws_a", intake, options, 0, now=now, receipt={"snapshot_id": "fixture", "excluded": ["245"],
                                                                "exclusion_start": now, "latest_night": "2027-01-14"})
    st.decline("ws_a", r["id"], "full", now=now + 1)
    assert env._already_asked("ws_a", r["id"], same, now + 2, intake) == (["018", "245"], now)
    changed = {**intake, "pickup": {"lat": 28.7, "lng": 77.2}}
    assert env._already_asked("ws_a", r["id"], same, now + 2, changed)[0] == []
    # A republished page whose only change is an empty newest column is not newer evidence (D-75) ...
    empty_col = snap("new", filed + [("2027-01-15", None, None)])
    assert env._already_asked("ws_a", r["id"], empty_col, now + 2, intake)[0] == ["018", "245"]
    # ... but the first filing for a newer night is: everyone is back in.
    newer = snap("newer", filed + [("2027-01-15", 4, "2027-01-15T12:00:00+05:30")])
    assert env._already_asked("ws_a", r["id"], newer, now + 2, intake)[0] == []
    assert env._already_asked("ws_a", r["id"], snap, now + 3601, intake)[0] == []
    with pytest.raises(NotFound):
        env._already_asked("ws_b", r["id"], snap, now + 2, intake)


# ---------- ingest ----------


def test_publish_then_skip_then_failure_keeps_last_good(env):
    r = publish()
    assert r["status"] == "published"
    assert publish(now=FETCH_TIME + 60)["status"] == "skipped"
    bad = publish(now=FETCH_TIME + 4 * 3600, html="<html>maintenance</html>")
    assert bad["status"] == "failed" and bad["snapshot_id"] == r["snapshot_id"]
    code, city = call(env, "GET", "/city")
    assert code == 200 and city["snapshot_id"] == r["snapshot_id"]
    assert city["ingest"]["ok"] is False


def test_contact_leak_blocks_publication(env):
    publish()
    leaked = FIXTURE.read_text(encoding="utf-8").replace("</body>", "<p>9812345678</p></body>")
    assert publish(now=FETCH_TIME + 4 * 3600, html=leaked)["status"] == "failed"


def test_city_summary_counts_reporting_shelters_only(env):
    publish()
    code, city = call(env, "GET", "/city")
    s = city["summary"]
    assert (s["shelters"], s["reporting"], s["occupied"], s["reporting_capacity"]) == (382, 240, 5831, 15358)
    assert city["last_night"] == "2026-12-16"
    kabir = next(x for x in city["shelters"] if x["code"] == "191")
    assert kabir["last_night_count"] is None and kabir["last"]["count"] is None
    assert "nsid" not in json.dumps(city["shelters"][0])


def test_no_data_yet_is_503(env):
    code, body = call(env, "GET", "/city")
    assert code == 503 and body["error"]["code"] == "no_data"


# ---------- sessions and options ----------


def test_options_require_a_volunteer_session(env):
    publish()
    code, _ = call(env, "POST", "/options", {"people": [{"category": "woman"}], "pickup": {"lat": 28.65, "lng": 77.23}})
    assert code == 401


def _session(api):
    code, s = call(api, "POST", "/sessions")
    assert code == 201
    return s["token"]


INTAKE = {"people": [{"category": "woman", "needs": {"wheelchair": "no"}},
                     {"category": "girl", "needs": {"wheelchair": "unknown"}}],
          "pickup": {"lat": 28.65432, "lng": 77.21987}, "note": "Call 9812345678 first"}


def test_options_shape_and_privacy(env):
    publish()
    tok = _session(env)
    code, d = call(env, "POST", "/options", INTAKE, tok)
    assert code == 200, d
    assert d["intake"]["pickup"] == {"lat": 28.654, "lng": 77.22}
    assert "9812345678" not in json.dumps(d)
    assert d["outcome"] in ("recommend", "confirm_first", "abstain")
    assert 1 <= len(d["options"]) <= 5
    assert any("step-free" in n for n in d["notes"])
    assert all(isinstance(o["approx_location"], bool) for o in d["options"])
    shown = {o["code"] for o in d["options"]}
    for u in d["unverified_nearby"]:  # listed apart from the options, and never a shelter that reported room last night
        assert u["code"] not in shown
        assert not (u["evidence"]["tier"] == "A" and u["evidence"]["had_room"] is True)


@pytest.mark.parametrize("bad", [
    {"people": [], "pickup": {"lat": 28.6, "lng": 77.2}},
    {"people": [{"category": "alien"}], "pickup": {"lat": 28.6, "lng": 77.2}},
    {"people": [{"category": "woman"}], "pickup": {"lat": 19.0, "lng": 72.8}},
    {"people": [{"category": "woman", "needs": {"wheelchair": "maybe"}}], "pickup": {"lat": 28.6, "lng": 77.2}},
])
def test_intake_validation(env, bad):
    publish()
    code, body = call(env, "POST", "/options", bad, _session(env))
    assert code == 400 and "error" in body


# ---------- referral through the API ----------


def _ok(d, i=0):
    """A create body that states every confirmation option i needs (simulated: no shelter is contacted)."""
    o = d["options"][i]
    return {"decision_id": d["decision_id"], "choice": i, "confirm_code": o["code"],
            "confirmed_suitability": o["suitability"]["verdict"] == "unknown",
            "confirmed_capacity": o["needs_capacity_confirmation"]}


def _search(env, tok, intake=INTAKE):
    code, d = call(env, "POST", "/options", intake, tok)
    assert code == 200, d
    return d


def test_referral_flow_with_idempotency_and_isolation(env):
    publish()
    tok = _session(env)
    d = _search(env, tok)
    assert d["decision_id"].startswith("dec_")
    body = _ok(d)
    code, r1 = call(env, "POST", "/referrals", body, tok, {"Idempotency-Key": "abc12345"})
    assert code == 201 and r1["state"] == "REQUESTED" and r1["seconds_left"] > 0
    assert r1["current"]["code"] == d["options"][0]["code"]
    assert r1["current"]["evidence_tier"] == d["options"][0]["evidence"]["tier"]
    code, r2 = call(env, "POST", "/referrals", body, tok, {"Idempotency-Key": "abc12345"})
    assert code == 200 and r2["id"] == r1["id"]
    assert "9812345678" not in json.dumps(r1) and "note" not in r1["intake"]

    other = _session(env)
    code, _ = call(env, "GET", f"/referrals/{r1['id']}", token=other)
    assert code == 404

    code, ct = call(env, "POST", "/sessions/caretaker", token=tok)
    assert code == 201 and ct["simulated"] is True
    ctok = ct["token"]
    code, _ = call(env, "POST", f"/caretaker/referrals/{r1['id']}/confirm", {}, tok)
    assert code == 401  # volunteer cannot act as caretaker
    code, err = call(env, "POST", f"/caretaker/referrals/{r1['id']}/confirm", {}, ctok)
    assert code == 409 and err["error"]["code"] == "no_pool"
    code, p = call(env, "PUT", f"/caretaker/places/{r1['current']['code']}", {"free": 2}, ctok)
    assert code == 400 and p["error"]["code"] == "invalid_version"  # the version is mandatory
    code, p = call(env, "PUT", f"/caretaker/places/{r1['current']['code']}", {"free": 2, "version": 0}, ctok)
    assert code == 200 and p["pool"]["version"] == 1
    code, p = call(env, "PUT", f"/caretaker/places/{r1['current']['code']}", {"free": 3, "version": 0}, ctok)
    assert code == 409 and p["error"]["code"] == "pool_changed" and p["error"]["detail"]["pool"]["version"] == 1
    code, held = call(env, "POST", f"/caretaker/referrals/{r1['id']}/confirm", {"hold_minutes": 30}, ctok)
    assert code == 200 and held["state"] == "HELD", held
    assert "arrival_after_hold" in held
    code, lst = call(env, "GET", "/referrals", token=tok)
    assert [r["id"] for r in lst["referrals"]] == [r1["id"]]


def test_referral_needs_a_server_decision(env):
    """Regression: clients used to send their own options, tiers and suitability."""
    publish()
    tok = _session(env)
    forged = {"intake": INTAKE, "options": [{"code": "018", "evidence_tier": "A", "suitability": "yes"}], "choice": 0}
    code, body = call(env, "POST", "/referrals", forged, tok, {"Idempotency-Key": "forge0001"})
    assert code == 400 and body["error"]["code"] in ("invalid_decision", "unexpected_field")
    code, body = call(env, "POST", "/referrals", {"decision_id": "dec_doesnotexist"}, tok, {"Idempotency-Key": "forge0002"})
    assert code == 409 and body["error"]["code"] == "decision_unknown"
    d = _search(env, tok)
    other = _session(env)
    code, body = call(env, "POST", "/referrals", _ok(d), other, {"Idempotency-Key": "forge0003"})
    assert code == 409 and body["error"]["code"] == "decision_unknown"  # another workspace's decision
    code, body = call(env, "POST", "/referrals", {**_ok(d), "choice": 9}, tok, {"Idempotency-Key": "forge0004"})
    assert code == 409 and body["error"]["code"] == "invalid_choice"
    code, body = call(env, "POST", "/referrals", {**_ok(d), "choice": True}, tok, {"Idempotency-Key": "forge0005"})
    assert code == 400 and body["error"]["code"] == "invalid_choice"  # a bool is not an index
    code, body = call(env, "POST", "/referrals", {**_ok(d), "options": []}, tok, {"Idempotency-Key": "forge0006"})
    assert code == 400 and body["error"]["code"] == "unexpected_field"


def test_unknown_suitability_needs_group_confirmation(env):
    publish()
    tok = _session(env)
    trans = {"people": [{"category": "transgender", "needs": {"wheelchair": "no"}}], "pickup": {"lat": 28.567, "lng": 77.21}}
    d = _search(env, tok, trans)
    i = next(i for i, o in enumerate(d["options"]) if o["suitability"]["verdict"] == "unknown")
    body = {**_ok(d, i), "confirmed_suitability": False}
    code, err = call(env, "POST", "/referrals", body, tok, {"Idempotency-Key": "conf00001"})
    assert code == 409 and err["error"]["code"] == "confirm_suitability"
    code, r = call(env, "POST", "/referrals", _ok(d, i), tok, {"Idempotency-Key": "conf00002"})
    assert code == 201 and r["current"]["confirmation"]["suitability"] is True
    assert r["current"]["confirmation"]["simulated"] is True and r["current"]["confirmation"]["code"] == d["options"][i]["code"]
    assert r["events"][0]["detail"]["confirmation"]["suitability"] is True


def test_same_key_with_a_changed_request_is_refused(env):
    publish()
    tok = _session(env)
    d = _search(env, tok)
    code, r = call(env, "POST", "/referrals", _ok(d), tok, {"Idempotency-Key": "mut000001"})
    assert code == 201
    code, err = call(env, "POST", "/referrals", {**_ok(d), "choice": 1}, tok, {"Idempotency-Key": "mut000001"})
    assert code == 409 and err["error"]["code"] == "idempotency_conflict"
    code, again = call(env, "POST", "/referrals", _ok(d), tok, {"Idempotency-Key": "mut000001"})
    assert code == 200 and again["id"] == r["id"]


def test_decision_receipt_is_stored_with_the_referral(env):
    publish()
    tok = _session(env)
    d = _search(env, tok)
    assert d["policy_version"]
    code, r = call(env, "POST", "/referrals", _ok(d), tok, {"Idempotency-Key": "rcpt00001"})
    from warmhandoff import auth

    rec = env.store().get(auth.verify(tok, "volunteer").workspace, r["id"])["receipt"]
    assert rec["policy_version"] == d["policy_version"] and rec["candidates"] == [o["code"] for o in d["options"]]
    assert rec["snapshot_id"] and rec["latest_night"] == d["latest_night"] and rec["decision_time"]


def test_decline_reason_must_be_listed(env):
    publish()
    tok = _session(env)
    d = _search(env, tok)
    _, r = call(env, "POST", "/referrals", _ok(d), tok, {"Idempotency-Key": "dcl000001"})
    _, ct = call(env, "POST", "/sessions/caretaker", token=tok)
    code, err = call(env, "POST", f"/caretaker/referrals/{r['id']}/decline", {"reason": "ring 98100 00000"}, ct["token"])
    assert code == 400 and err["error"]["code"] == "invalid_reason"
    code, out = call(env, "POST", f"/caretaker/referrals/{r['id']}/decline", {"reason": "Full tonight"}, ct["token"])
    assert code == 200 and out["events"][-1]["detail"]["reason_code"] == "full"


@pytest.mark.parametrize("bad", [
    {"people": [{"category": "man", "needs": ["wheelchair"]}], "pickup": {"lat": 28.6, "lng": 77.2}},
    {"people": [{"category": "man", "phone": "x"}], "pickup": {"lat": 28.6, "lng": 77.2}},
    {"people": [{"category": "man"}], "pickup": {"lat": True, "lng": 77.2}},
    {"people": [{"category": "man"}], "pickup": {"lat": 28.6, "lng": 77.2}, "name": "x"},
])
def test_intake_rejects_unexpected_shapes(env, bad):
    publish()
    code, body = call(env, "POST", "/options", bad, _session(env))
    assert code == 400, body


def test_missing_idempotency_key(env):
    publish()
    code, body = call(env, "POST", "/referrals", {"decision_id": "dec_abcdefgh"}, _session(env))
    assert code == 400 and body["error"]["code"] == "idempotency_key"


def test_unknown_route_and_bad_json(env):
    assert call(env, "GET", "/nope")[0] == 404
    r = env.handler({"rawPath": "/options", "requestContext": {"http": {"method": "POST"}}, "headers": {},
                     "body": "{not json"}, None)
    assert r["statusCode"] == 400


def test_cors_preflight_is_answered_without_auth(env):
    event = {"rawPath": "/referrals", "requestContext": {"http": {"method": "OPTIONS"}},
             "headers": {"origin": "http://localhost:5173", "access-control-request-method": "POST"}}
    assert env.handler(event, None)["statusCode"] == 204
