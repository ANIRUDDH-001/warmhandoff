"""Referral workflow against a moto DynamoDB table, plus signed sessions."""

from __future__ import annotations

import boto3
import pytest
from moto import mock_aws

from warmhandoff import auth
from warmhandoff.referrals import HOLD_MINUTES, REPLY_SECONDS, Conflict, NotFound, Store

T = 1_800_000_000.0
KEY = b"test-key"


def opt(code, name="x"):
    return {"code": code, "name": name, "eta_s": 600}


INTAKE = {"group_size": 2, "people": [{"category": "woman"}, {"category": "girl"}], "pickup": {"lat": 28.65, "lng": 77.23}}
OPTIONS = [opt("018"), opt("098"), opt("245")]


@pytest.fixture
def store():
    with mock_aws():
        c = boto3.client("dynamodb", region_name="ap-southeast-2")
        c.create_table(
            TableName="t", BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        )
        scheduled = []
        s = Store(c, "t", schedule=lambda ws, rid, at: scheduled.append((ws, rid, at)))
        s.scheduled = scheduled
        yield s


def test_happy_path_and_audit(store):
    r = store.create("ws_a", INTAKE, OPTIONS, 0, now=T)
    assert r["state"] == "REQUESTED" and r["expires_at"] == T + REPLY_SECONDS
    store.set_places("ws_a", "018", 3, now=T + 10)
    r = store.confirm("ws_a", r["id"], now=T + 20)
    assert r["state"] == "HELD" and r["expires_at"] == T + 20 + HOLD_MINUTES * 60
    assert store.pool("ws_a", "018")["available"] == 1
    r = store.arrived("ws_a", r["id"], now=T + 600)
    assert r["state"] == "ARRIVED"
    assert [e["type"] for e in r["events"]] == ["requested", "held", "arrived"]
    assert [e["simulated"] for e in r["events"]] == [False, True, True]
    assert store.pool("ws_a", "018")["held"] == 0
    assert len(store.scheduled) == 2  # reply deadline, hold expiry


def test_lazy_expiry_of_unanswered_request(store):
    r = store.create("ws_a", INTAKE, OPTIONS, 0, now=T)
    r = store.get("ws_a", r["id"], now=T + REPLY_SECONDS + 1)
    assert r["state"] == "EXPIRED"
    with pytest.raises(Conflict):
        store.confirm("ws_a", r["id"], now=T + REPLY_SECONDS + 2)


def test_confirm_exactly_at_deadline_is_refused(store):
    r = store.create("ws_a", INTAKE, OPTIONS, 0, now=T)
    store.set_places("ws_a", "018", 5, now=T)
    with pytest.raises(Conflict):
        store.confirm("ws_a", r["id"], now=T + REPLY_SECONDS)


def test_expired_hold_releases_places(store):
    r = store.create("ws_a", INTAKE, OPTIONS, 0, now=T)
    store.set_places("ws_a", "018", 2, now=T)
    store.confirm("ws_a", r["id"], hold_minutes=10, now=T + 5)
    assert store.pool("ws_a", "018")["available"] == 0
    r = store.get("ws_a", r["id"], now=T + 5 + 600)
    assert r["state"] == "EXPIRED"
    assert store.pool("ws_a", "018")["available"] == 2
    assert r["events"][-1]["detail"] == {"was": "held"}


def test_fifty_requests_for_three_places(store):
    single = dict(INTAKE, group_size=1)
    ids = [store.create("ws_a", single, OPTIONS, 0, now=T)["id"] for _ in range(50)]
    store.set_places("ws_a", "018", 3, now=T)
    held = 0
    for rid in ids:
        try:
            store.confirm("ws_a", rid, now=T + 1)
            held += 1
        except Conflict as e:
            assert "not enough free places" in str(e)
    assert held == 3
    assert store.pool("ws_a", "018") ["available"] == 0


def test_group_needs_room_for_everyone(store):
    r = store.create("ws_a", dict(INTAKE, group_size=3), OPTIONS, 0, now=T)
    store.set_places("ws_a", "018", 2, now=T)
    with pytest.raises(Conflict, match="not enough"):
        store.confirm("ws_a", r["id"], now=T + 1)


def test_decline_then_fallback_to_next_option(store):
    r = store.create("ws_a", INTAKE, OPTIONS, 0, now=T)
    r = store.decline("ws_a", r["id"], "Full tonight", now=T + 30)
    assert r["state"] == "DECLINED"
    r = store.fallback("ws_a", r["id"], now=T + 40)
    assert r["state"] == "REQUESTED" and r["current"]["code"] == "098" and r["attempt"] == 1
    store.decline("ws_a", r["id"], "No", now=T + 50)
    store.fallback("ws_a", r["id"], now=T + 60)
    store.decline("ws_a", r["id"], "No", now=T + 70)
    with pytest.raises(Conflict, match="no more options"):
        store.fallback("ws_a", r["id"], now=T + 80)


def test_fallback_not_allowed_while_open(store):
    r = store.create("ws_a", INTAKE, OPTIONS, 0, now=T)
    with pytest.raises(Conflict):
        store.fallback("ws_a", r["id"], now=T + 1)


def test_cancel_held_returns_places(store):
    r = store.create("ws_a", INTAKE, OPTIONS, 0, now=T)
    store.set_places("ws_a", "018", 4, now=T)
    store.confirm("ws_a", r["id"], now=T + 1)
    store.cancel("ws_a", r["id"], now=T + 2)
    assert store.pool("ws_a", "018")["available"] == 4


def test_extension_flow(store):
    r = store.create("ws_a", INTAKE, OPTIONS, 0, now=T)
    store.set_places("ws_a", "018", 4, now=T)
    r = store.confirm("ws_a", r["id"], hold_minutes=20, now=T + 1)
    until = r["expires_at"]
    store.request_extension("ws_a", r["id"], now=T + 60)
    with pytest.raises(Conflict):
        store.request_extension("ws_a", r["id"], now=T + 61)
    r = store.grant_extension("ws_a", r["id"], now=T + 120)
    assert r["expires_at"] == until + 15 * 60 and r["extension"] == "granted"


def test_workspaces_are_isolated(store):
    r = store.create("ws_a", INTAKE, OPTIONS, 0, now=T)
    with pytest.raises(NotFound):
        store.get("ws_b", r["id"], now=T)
    assert store.list("ws_b", now=T) == []
    store.set_places("ws_b", "018", 9, now=T)
    assert store.pool("ws_a", "018") is None


def test_idempotency_record(store):
    assert store.idem_get("ws_a", "k1") is None
    assert store.idem_put("ws_a", "k1", {"id": "ref_1"}, now=T)
    assert not store.idem_put("ws_a", "k1", {"id": "ref_2"}, now=T)
    assert store.idem_get("ws_a", "k1") == {"id": "ref_1"}


def test_schedule_failure_does_not_break_requests(store):
    def boom(*a):
        raise RuntimeError("scheduler down")

    store.schedule = boom
    assert store.create("ws_a", INTAKE, OPTIONS, 0, now=T)["state"] == "REQUESTED"


# ---------- sessions ----------


def test_session_roundtrip_and_roles():
    tok = auth.issue("ws_abc", "volunteer", now=T, key=KEY)
    s = auth.verify(tok, "volunteer", now=T + 5, key=KEY)
    assert s.workspace == "ws_abc"
    with pytest.raises(auth.AuthError):
        auth.verify(tok, "caretaker", now=T + 5, key=KEY)


def test_session_tamper_and_expiry():
    tok = auth.issue("ws_abc", "volunteer", now=T, key=KEY)
    body, sig = tok.split(".")
    forged = auth._b64(b'{"exp":9999999999,"role":"volunteer","ws":"ws_other"}') + "." + sig
    with pytest.raises(auth.AuthError):
        auth.verify(forged, now=T, key=KEY)
    with pytest.raises(auth.AuthError):
        auth.verify(tok, now=T + auth.SESSION_SECONDS + 1, key=KEY)
    with pytest.raises(auth.AuthError):
        auth.verify("garbage", now=T, key=KEY)
    with pytest.raises(auth.AuthError):
        auth.verify(tok, now=T, key=b"other-key")
