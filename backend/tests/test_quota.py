"""Rate limits that protect cost without letting a few clients lock everyone out (F-04, D-77).

Limits are read from api.QUOTAS so the arithmetic below states the policy rather than restating numbers:
sessions 20 per source per 10 min (global 300); options 60 per source per 10 min, 10 per workspace per
minute (global 3000/h); allocation 30 per source and 10 per workspace per minute (global 600/min); the
Amazon Location budget (300/h) is soft.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_allocation import PATH, scenario
from test_api import env, publish  # noqa: F401  (env is the moto fixture)

ALLOC = scenario()

INTAKE = {"people": [{"category": "man", "needs": {"wheelchair": "no", "deaddiction": "no", "unwell": "no"}}],
          "pickup": {"lat": 28.6676, "lng": 77.2283}}
NOW = 1_800_000_000  # a 10-minute and 1-minute window boundary: 1_800_000_000 % 600 == 0


def raw(api, method, path, body=None, token=None, ip="203.0.113.7", headers=None):
    h = dict(headers or {})
    if token:
        h["Authorization"] = f"Bearer {token}"
    ctx = {"http": {"method": method}, "requestId": "req"}
    if ip is not None:
        ctx["http"]["sourceIp"] = ip
    r = api.handler({"rawPath": path, "requestContext": ctx, "headers": h,
                     "body": json.dumps(body) if body is not None else None}, None)
    return r["statusCode"], (json.loads(r["body"]) if r["body"] else None), r["headers"]


@pytest.fixture
def api(env, monkeypatch):  # noqa: F811
    clock = {"now": float(NOW)}
    monkeypatch.setattr(env.time, "time", lambda: clock["now"])
    env.clock = clock
    return env


def session(api, ip="203.0.113.7"):
    s, b, _ = raw(api, "POST", "/sessions", ip=ip)
    assert s == 201, b
    return b["token"]


def limit(api, action, scope):
    return next(lim for sc, _, lim in api.QUOTAS[action] if sc == scope)


def test_one_source_exhausts_only_its_own_session_quota(api):
    n = limit(api, "sessions", "source")
    for _ in range(n):
        session(api, "203.0.113.7")
    s, b, h = raw(api, "POST", "/sessions", ip="203.0.113.7")
    assert s == 429 and b["error"]["code"] == "rate_limit" and h["retry-after"] == "600"
    assert session(api, "198.51.100.20")  # an unrelated network is unaffected


def test_window_expiry_restores_the_source(api):
    for _ in range(limit(api, "sessions", "source")):
        session(api)
    api.clock["now"] = NOW + 599
    s, _, h = raw(api, "POST", "/sessions")
    assert s == 429 and h["retry-after"] == "1"
    api.clock["now"] = NOW + 600
    assert session(api)


def test_volunteers_behind_one_nat_can_all_search(api):
    """Six volunteers at one shelter-outreach desk (one public IP), each searching ten times in a minute."""
    publish(now=NOW - 3600)
    tokens = [session(api) for _ in range(6)]
    statuses = [raw(api, "POST", "/options", INTAKE, token=t)[0] for t in tokens for _ in range(10)]
    assert statuses == [200] * 60 == [200] * limit(api, "options", "source")
    assert raw(api, "POST", "/options", INTAKE, token=tokens[0])[0] == 429  # the 61st from that network


def test_many_anonymous_workspaces_cannot_lock_out_another_network(api):
    """The audited attack: several workspaces from one client drain the shared allocation quota."""
    publish(now=NOW - 3600)
    attacker = [session(api, "192.0.2.66") for _ in range(10)]
    codes = [raw(api, "POST", PATH, ALLOC, token=t, ip="192.0.2.66")[0]
             for t in attacker for _ in range(10)]
    assert codes.count(429) == 100 - limit(api, "allocation", "source")  # capped per source, not per workspace
    victim = session(api, "198.51.100.20")
    s, b, _ = raw(api, "POST", PATH, ALLOC, token=victim, ip="198.51.100.20")
    assert s == 200 and b["mode"] == "assess", b


def test_allocation_does_not_consume_referral_search_quota(api):
    publish(now=NOW - 3600)
    t = session(api)
    for _ in range(limit(api, "allocation", "workspace")):
        assert raw(api, "POST", PATH, ALLOC, token=t)[0] == 200
    assert raw(api, "POST", PATH, ALLOC, token=t)[0] == 429
    assert raw(api, "POST", "/options", INTAKE, token=t)[0] == 200


def test_missing_or_malformed_source_shares_one_strict_bucket(api):
    n = limit(api, "sessions", "source")
    for i in range(n):
        assert raw(api, "POST", "/sessions", ip=None if i % 2 else "not-an-ip")[0] == 201
    assert raw(api, "POST", "/sessions", ip=None)[0] == 429
    assert raw(api, "POST", "/sessions", ip="999.1.1.1")[0] == 429
    assert session(api, "203.0.113.7")  # real addresses keep their own buckets


def test_forwarding_headers_are_ignored(api):
    for i in range(limit(api, "sessions", "source")):
        raw(api, "POST", "/sessions", headers={"X-Forwarded-For": f"10.0.0.{i}"})
    s, _, _ = raw(api, "POST", "/sessions", headers={"X-Forwarded-For": "10.9.9.9"})
    assert s == 429


def test_ipv6_is_grouped_by_64(api):
    assert api.source_bucket("2001:db8:1:2::1") == api.source_bucket("2001:db8:1:2:ffff::9")
    assert api.source_bucket("2001:db8:1:2::1") != api.source_bucket("2001:db8:1:3::1")
    assert api.source_bucket("::ffff:203.0.113.7") == api.source_bucket("203.0.113.7") == "203.0.113.7"
    for _ in range(limit(api, "sessions", "source")):
        session(api, "2001:db8:1:2::1")
    assert raw(api, "POST", "/sessions", ip="2001:db8:1:2:abcd::5")[0] == 429


def test_concurrent_requests_cannot_overshoot(api, monkeypatch):
    from test_p0 import Atomic
    from warmhandoff.referrals import Store

    st = Store(Atomic(api.store().client), "t")
    monkeypatch.setattr(api, "store", lambda: st)
    n = limit(api, "sessions", "source")
    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(lambda _: raw(api, "POST", "/sessions")[0], range(n + 7)))
    assert codes.count(201) == n and codes.count(429) == 7


def test_no_source_address_is_stored(api):
    session(api, "203.0.113.7")
    session(api, "2001:db8:1:2::1")
    items = json.dumps(api.store().client.scan(TableName="t")["Items"])
    assert "203.0.113.7" not in items and "2001:db8" not in items and "#src#" in items


def test_global_ceiling_still_applies(api, monkeypatch):
    monkeypatch.setitem(api.QUOTAS, "sessions", (("source", 600, 20), ("global", 600, 3)))
    assert [raw(api, "POST", "/sessions", ip=f"198.51.100.{i}")[0] for i in range(4)] == [201, 201, 201, 429]


def test_exhausted_routing_budget_falls_back_to_labelled_estimates(api, monkeypatch):
    from warmhandoff.domain.ranking import Leg

    publish(now=NOW - 3600)
    calls = []

    class Road(api.LocationRouter):
        def legs(self, origin, dests):
            calls.append(len(dests))
            return [Leg(1000.0, 120.0, "road") for _ in dests]

    monkeypatch.setattr(api, "router", lambda: Road())
    monkeypatch.setitem(api.QUOTAS, "routing", (("global", 3600, 1),))
    t = session(api)
    s, first, _ = raw(api, "POST", "/options", INTAKE, token=t)
    assert s == 200 and first["routing"] == "road" and len(calls) == 1
    s, second, _ = raw(api, "POST", "/options", INTAKE, token=t)
    assert s == 200 and second["routing"] == "estimate" and len(calls) == 1  # no paid call, no 429
    assert any("straight-line estimates" in n for n in second["notes"])
