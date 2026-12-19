"""P0 hardening regressions: idempotency, capacity invariants, state machine, confirmation policy, expiry recovery."""

from __future__ import annotations

import threading

import boto3
import pytest
from moto import mock_aws

from warmhandoff.referrals import (
    FALLBACK_SECONDS, IDEM_RETAIN_SECONDS, REPLY_SECONDS, TRANSITIONS, Busy, Confirmation, Conflict, Replay, Store,
    check_confirmation, request_hash,
)

T = 1_800_000_000.0
INTAKE = {"group_size": 2, "people": [{"category": "man"}, {"category": "man"}], "pickup": {"lat": 28.6, "lng": 77.2}}


def opt(code, **kw):
    return {"code": code, "name": code, "eta_s": 600, "evidence_group": 0, "suitability": "yes",
            "needs_confirmation": False, "to_confirm": [], **kw}


OPTS = [opt("018"), opt("098"), opt("245")]
H = request_hash({"decision_id": "dec_x", "choice": 0})


class Atomic:
    """moto is not thread-safe; DynamoDB executes each call (incl. a whole transaction) atomically. Serialising calls
    models that faithfully while threads still interleave *between* calls, which is where the races live."""

    def __init__(self, client):
        self._c, self._lock = client, threading.Lock()
        self.exceptions = client.exceptions

    def __getattr__(self, name):
        fn = getattr(self._c, name)

        def call(*a, **k):
            with self._lock:
                return fn(*a, **k)
        return call


@pytest.fixture
def store():
    with mock_aws():
        c = boto3.client("dynamodb", region_name="ap-southeast-2")
        c.create_table(
            TableName="t", BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        )
        s = Store(Atomic(c), "t", schedule=lambda *a: s.scheduled.append(a), sleep=lambda _s: None)
        s.scheduled = []
        yield s


def sp(store, code, free, now, ws="ws_a"):
    cur = store.pool(ws, code)
    return store.set_places(ws, code, free, expected_version=cur["version"] if cur else 0, now=now)


def all_events(store, rid, ws="ws_a"):
    return [e["type"] for e in store.events(ws, rid)]


# ---------- P0-B idempotency ----------


def test_same_key_same_request_returns_original_even_after_recommendation_expired(store):
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T, idem_key="k1", req_hash=H, decision_id="dec_x")
    with pytest.raises(Replay) as e:  # lost response, retried much later: still the original referral
        store.create("ws_a", INTAKE, OPTS, 0, now=T + IDEM_RETAIN_SECONDS - 1, idem_key="k1", req_hash=H,
                     decision_id="dec_x")
    assert e.value.rid == r["id"]
    assert len(store.list("ws_a", now=T + 1)) == 1 and all_events(store, r["id"]) == ["requested"]


def test_same_key_different_request_is_a_conflict_and_changes_nothing(store):
    store.create("ws_a", INTAKE, OPTS, 0, now=T, idem_key="k1", req_hash=H, decision_id="dec_x")
    with pytest.raises(Conflict) as e:
        store.create("ws_a", INTAKE, OPTS, 1, now=T + 1, idem_key="k1", req_hash=request_hash({"choice": 1}),
                     decision_id="dec_x")
    assert e.value.code == "idempotency_conflict"
    assert len(store.list("ws_a", now=T + 1)) == 1


def test_idempotency_lookup_runs_before_choice_and_confirmation_checks(store):
    store.create("ws_a", INTAKE, OPTS, 0, now=T, idem_key="k1", req_hash=H)
    with pytest.raises(Replay):  # options or policy changing later doesn't turn a retry into an error
        store.create("ws_a", INTAKE, [], 7, now=T + 5, idem_key="k1", req_hash=H)


def test_twenty_concurrent_same_key_requests_create_exactly_one_referral(store):
    results, lock = [], threading.Lock()

    def go():
        try:
            out = ("created", store.create("ws_a", INTAKE, OPTS, 0, now=T, idem_key="k20", req_hash=H,
                                           decision_id="dec_x")["id"])
        except Replay as e:
            out = ("replay", e.rid)
        except (Busy, Conflict) as e:
            out = (type(e).__name__, str(e))
        with lock:
            results.append(out)

    threads = [threading.Thread(target=go) for _ in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    refs = store.list("ws_a", now=T)
    assert len(refs) == 1
    assert sum(1 for k, _ in results if k == "created") == 1
    assert {rid for k, rid in results if k in ("created", "replay")} == {refs[0]["id"]}
    assert all(k in ("created", "replay", "Busy") for k, _ in results), results  # never a second referral or a 409
    assert all_events(store, refs[0]["id"]) == ["requested"]
    assert len(store.scheduled) == 1


def test_one_recommendation_starts_one_referral(store):
    store.create("ws_a", INTAKE, OPTS, 0, now=T, idem_key="k1", req_hash=H, decision_id="dec_x")
    with pytest.raises(Conflict) as e:  # a new key cannot start a second referral from the same search
        store.create("ws_a", INTAKE, OPTS, 0, now=T, idem_key="k2", req_hash=H, decision_id="dec_x")
    assert e.value.code == "decision_used"


# ---------- P0-C capacity ----------


def test_pool_edits_need_the_version_they_started_from(store):
    p = sp(store, "018", 3, T)
    with pytest.raises(Conflict) as e:
        store.set_places("ws_a", "018", 5, expected_version=0, now=T + 1)
    assert e.value.code == "pool_changed" and e.value.detail["pool"]["version"] == p["version"]
    store.set_places("ws_a", "098", 1, expected_version=0, now=T)
    with pytest.raises(Conflict) as e:  # creating a pool someone else just created
        store.set_places("ws_a", "098", 2, expected_version=0, now=T)
    assert e.value.code == "pool_changed"


def test_stale_count_after_a_hold_is_refused(store):
    a = store.create("ws_a", {**INTAKE, "group_size": 1}, OPTS, 0, now=T)
    seen = sp(store, "018", 1, T)
    store.confirm("ws_a", a["id"], now=T + 1)
    with pytest.raises(Conflict) as e:
        store.set_places("ws_a", "018", 1, expected_version=seen["version"], now=T + 2)
    assert e.value.code == "pool_changed"
    with pytest.raises(Conflict) as e:
        sp(store, "018", 0, T + 2)
    assert e.value.code == "below_held"
    p = store.pool("ws_a", "018")
    assert (p["free"], p["held"], p["available"]) == (1, 1, 0)


@pytest.mark.parametrize("free", [-1, 11])
def test_counts_are_bounded_by_listed_capacity(store, free):
    with pytest.raises(Conflict) as e:
        store.set_places("ws_a", "018", free, expected_version=0, now=T, limit=10)
    assert e.value.code == "invalid_places"


def test_overdue_hold_does_not_block_a_new_hold(store):
    a = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 2, T)
    store.confirm("ws_a", a["id"], hold_minutes=5, now=T + 1)
    b = store.create("ws_a", INTAKE, OPTS, 0, now=T + 400)
    assert store.confirm("ws_a", b["id"], now=T + 401)["state"] == "HELD"  # A's overdue hold was swept first
    assert store.get("ws_a", a["id"], now=T + 401)["state"] == "EXPIRED"
    p = store.pool("ws_a", "018")
    assert (p["held"], p["available"]) == (2, 0)


def test_release_and_arrival_happen_once(store):
    a = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 4, T)
    store.confirm("ws_a", a["id"], now=T + 1)
    store.arrived("ws_a", a["id"], now=T + 2)
    for act in (store.arrived, store.cancel):
        with pytest.raises(Conflict):
            act("ws_a", a["id"], now=T + 3)
    assert store.get("ws_a", a["id"], now=T + 10_000)["state"] == "ARRIVED"  # never expires after arrival
    p = store.pool("ws_a", "018")
    assert (p["free"], p["held"], p["available"]) == (2, 0, 2)


def test_concurrent_holds_never_over_allocate(store):
    ids = [store.create("ws_a", {**INTAKE, "group_size": 1}, OPTS, 0, now=T)["id"] for _ in range(12)]
    sp(store, "018", 3, T)
    ok = []

    def hold(rid):
        try:
            store.confirm("ws_a", rid, now=T + 1)
            ok.append(rid)
        except (Conflict, Busy):
            pass

    threads = [threading.Thread(target=hold, args=(r,)) for r in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    p = store.pool("ws_a", "018")
    assert len(ok) == p["held"] <= 3 and p["available"] == 3 - len(ok) >= 0


# ---------- P0-D state machine ----------


def test_transition_table_is_closed():
    assert TRANSITIONS["ARRIVED"] == set()
    for src, dsts in TRANSITIONS.items():
        assert dsts <= set(TRANSITIONS), src


def test_fallback_starts_a_clean_attempt(store):
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 4, T)
    store.confirm("ws_a", r["id"], hold_minutes=20, now=T + 1)
    store.request_extension("ws_a", r["id"], now=T + 2)
    store.cancel("ws_a", r["id"], now=T + 3)
    r = store.fallback("ws_a", r["id"], now=T + 4)
    assert r["attempt_seq"] == 2 and r["current"]["code"] == "098" and r["tried"] == ["018", "098"]
    assert "extension" not in r and "held_at" not in r and r["expires_at"] == int(T + 4) + REPLY_SECONDS
    sp(store, "098", 4, T + 5)
    r = store.confirm("ws_a", r["id"], now=T + 6)
    assert store.request_extension("ws_a", r["id"], now=T + 7)["extension"] == "requested"  # fresh allowance


def test_fallback_on_stale_options_is_refused(store):
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T, receipt={"latest_night": "2026-12-16"}, decision_created_at=int(T))
    store.decline("ws_a", r["id"], "full", now=T + 1)
    # The store enforces whatever freshness verdict the API computes (stale_reason, tested in
    # test_fallback_freshness.py against real snapshot shapes) and the 60-minute limit on its own.
    seen = []
    with pytest.raises(Conflict) as e:
        store.fallback("ws_a", r["id"], now=T + 2, still_valid=lambda item, opt: seen.append(opt["code"]) or "new_night")
    assert e.value.code == "options_stale" and e.value.detail == {"reason": "new_night"} and seen == ["098"]
    with pytest.raises(Conflict) as e:
        store.fallback("ws_a", r["id"], now=T + FALLBACK_SECONDS + 1, still_valid=lambda item, opt: None)
    assert e.value.code == "options_stale" and e.value.detail == {"reason": "too_old"}
    assert store.get("ws_a", r["id"], T + 3)["state"] == "DECLINED"  # a refused fallback changes nothing
    assert store.fallback("ws_a", r["id"], now=T + 3, still_valid=lambda item, opt: None)["state"] == "REQUESTED"


def test_decline_reasons_are_an_enum(store):
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    with pytest.raises(Conflict) as e:
        store.decline("ws_a", r["id"], "Call 98xxxxxx for details", now=T + 1)
    assert e.value.code == "invalid_reason"
    r = store.decline("ws_a", r["id"], "needs_not_met", now=T + 2)
    assert r["events"][-1]["detail"]["reason_code"] == "needs_not_met"


def test_exact_boundaries(store):
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 4, T)
    assert store.get("ws_a", r["id"], now=T + REPLY_SECONDS - 1)["state"] == "REQUESTED"
    with pytest.raises(Conflict):
        store.confirm("ws_a", r["id"], now=T + REPLY_SECONDS)  # deadline is exclusive
    assert store.get("ws_a", r["id"], now=T + REPLY_SECONDS)["state"] == "EXPIRED"


def test_audit_log_is_append_only_and_attempt_tagged(store):
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    store.decline("ws_a", r["id"], "full", now=T)
    store.fallback("ws_a", r["id"], now=T)
    ev = store.events("ws_a", r["id"])
    assert sorted(e["type"] for e in ev) == ["declined", "fallback", "requested"]  # same ms: none overwritten
    assert sorted(e["detail"]["attempt_seq"] for e in ev) == [1, 1, 2]


# ---------- P0-E confirmation policy ----------


@pytest.mark.parametrize("option,conf,code", [
    (opt("018", suitability="no"), Confirmation("018", True, True), "incompatible"),
    (opt("018", suitability="unknown", needs_confirmation=True), None, "confirm_suitability"),
    (opt("018", evidence_group=1), None, "confirm_capacity"),
    (opt("018", evidence_group=3, suitability="unknown"), Confirmation("018", True, False), "confirm_capacity"),
    (opt("018", evidence_group=1), Confirmation("098", True, True), "confirmation_mismatch"),
    (opt("018", evidence_group=1), Confirmation(None, True, True), "confirmation_mismatch"),
    ({k: v for k, v in opt("018").items() if k != "evidence_group"}, None, "confirm_capacity"),  # pre-P0 option
])
def test_confirmation_bypass_attempts_are_refused(option, conf, code):
    with pytest.raises(Conflict) as e:
        check_confirmation(option, conf, 1, T)
    assert e.value.code == code


def test_confirmation_is_stored_bound_and_marked_simulated(store):
    o = [opt("018", suitability="unknown", needs_confirmation=True, evidence_group=1, to_confirm=["Wheelchair access"])]
    r = store.create("ws_a", INTAKE, o, 0, now=T, confirm=Confirmation("018", True, True))
    c = r["current"]["confirmation"]
    assert c == {"code": "018", "attempt_seq": 1, "suitability": True, "capacity": True,
                 "to_confirm": ["Wheelchair access"], "by": "volunteer", "at": int(T), "simulated": True}


def test_fallback_needs_its_own_confirmation(store):
    o = [opt("018"), opt("098", evidence_group=2)]
    r = store.create("ws_a", INTAKE, o, 0, now=T)
    store.decline("ws_a", r["id"], "full", now=T + 1)
    with pytest.raises(Conflict) as e:  # the first shelter's (non-)confirmation never carries over
        store.fallback("ws_a", r["id"], now=T + 2)
    assert e.value.code == "confirm_capacity"
    r = store.fallback("ws_a", r["id"], now=T + 2, confirm=Confirmation("098", False, True))
    assert r["current"]["confirmation"]["attempt_seq"] == 2


def test_hold_rechecks_the_stored_confirmation(store, monkeypatch):
    o = [opt("018", evidence_group=1)]
    r = store.create("ws_a", INTAKE, o, 0, now=T, confirm=Confirmation("018", False, True))
    sp(store, "018", 4, T)
    item = store._get_raw("ws_a", r["id"])
    monkeypatch.setattr(store, "_get_raw", lambda ws, rid: {**item, "current": {**item["current"], "confirmation": None}})
    with pytest.raises(Conflict) as e:  # a referral without its confirmation can't be held
        store.confirm("ws_a", r["id"], now=T + 1)
    assert e.value.code == "confirm_capacity"


# ---------- P0-F durable expiry ----------


def test_reconciler_expires_holds_when_the_schedule_was_never_created(store):
    def boom(*a):
        raise RuntimeError("scheduler down")

    store.schedule = boom
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 2, T)
    store.confirm("ws_a", r["id"], hold_minutes=5, now=T + 1)
    assert store.reconcile(now=T + REPLY_SECONDS) == {"markers": 1, "expired": 0, "more": False}  # already held
    out = store.reconcile(now=T + 1 + 300)
    assert out["markers"] == 1 and out["expired"] == 1
    assert store._get_raw("ws_a", r["id"])["state"] == "EXPIRED"
    p = store.pool("ws_a", "018")
    assert (p["held"], p["available"]) == (0, 2)
    assert store.reconcile(now=T + 10_000)["markers"] == 0  # markers are consumed: bounded, no rescans


@pytest.mark.parametrize("failure", [Busy("throttled"), Conflict("transaction conflict")])
def test_reconciler_preserves_failed_expiry_marker(store, monkeypatch, failure):
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 2, T)
    store.confirm("ws_a", r["id"], hold_minutes=5, now=T + 1)
    store.reconcile(now=T + REPLY_SECONDS)
    real = store._tx

    def fail(ops):
        raise failure

    monkeypatch.setattr(store, "_tx", fail)
    now = T + 301
    assert store.reconcile(now=now)["markers"] == 0
    assert store._get_raw("ws_a", r["id"])["state"] == "HELD"
    assert store.pool("ws_a", "018")["held"] == 2
    monkeypatch.setattr(store, "_tx", real)
    assert store.reconcile(now=now)["expired"] == 1
    assert store.pool("ws_a", "018")["held"] == 0
    assert store.reconcile(now=now)["markers"] == 0


def test_reconciliation_cursor_progresses_past_persistent_failure(store, monkeypatch):
    first = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    second = store.create("ws_a", INTAKE, OPTS, 0, now=T + 1)
    real = store._tx

    def fail_first(ops):
        if ops[0].get("Update", {}).get("Key", {}).get("sk", {}).get("S") == first["sk"]:
            raise Busy("first item is throttled")
        real(ops)

    monkeypatch.setattr(store, "_tx", fail_first)
    now = T + REPLY_SECONDS + 1
    assert store.reconcile(now=now, limit=1)["markers"] == 0
    assert store.reconcile(now=now, limit=1)["expired"] == 1
    assert store._get_raw("ws_a", second["id"])["state"] == "EXPIRED"
    assert store._get_raw("ws_a", first["id"])["state"] == "REQUESTED"


def test_reconcile_recovers_from_dynamodb_throttle_and_marker_delete_failure(store, monkeypatch):
    from botocore.exceptions import ClientError

    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 2, T)
    store.confirm("ws_a", r["id"], hold_minutes=5, now=T + 1)
    store.reconcile(now=T + REPLY_SECONDS)
    tx = store.client.transact_write_items
    delete = store.client.delete_item

    def throttle(**kwargs):
        raise ClientError({"Error": {"Code": "ThrottlingException", "Message": "injected"}}, "TransactWriteItems")

    monkeypatch.setattr(store.client, "transact_write_items", throttle)
    now = T + 301
    assert store.reconcile(now=now)["markers"] == 0
    assert store.pool("ws_a", "018")["held"] == 2
    monkeypatch.setattr(store.client, "transact_write_items", tx)

    def fail_marker_delete(**kwargs):
        if kwargs["Key"]["pk"]["S"] == "DUE":
            raise ClientError({"Error": {"Code": "ThrottlingException", "Message": "injected"}}, "DeleteItem")
        return delete(**kwargs)

    monkeypatch.setattr(store.client, "delete_item", fail_marker_delete)
    assert store.reconcile(now=now)["markers"] == 0
    assert store.pool("ws_a", "018")["held"] == 0
    assert store._get_raw("ws_a", r["id"])["state"] == "EXPIRED"
    monkeypatch.setattr(store.client, "delete_item", delete)
    assert store.reconcile(now=now)["markers"] == 1
    assert all_events(store, r["id"]).count("expired") == 1


def test_duplicate_delayed_and_old_attempt_events_change_nothing(store):
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    store.decline("ws_a", r["id"], "full", now=T + 1)
    store.fallback("ws_a", r["id"], now=T + 2)
    # the first attempt's reply event fires late, twice: the new attempt is still open
    for _ in range(2):
        assert store.expire_due("ws_a", r["id"], now=T + REPLY_SECONDS, attempt_seq=1)["state"] == "REQUESTED"
    sp(store, "098", 3, T + 3)
    r = store.confirm("ws_a", r["id"], hold_minutes=10, now=T + 4)
    store.request_extension("ws_a", r["id"], now=T + 5)
    r = store.grant_extension("ws_a", r["id"], now=T + 6)
    # the pre-extension hold event arrives: the hold is not yet overdue
    assert store.expire_due("ws_a", r["id"], now=T + 4 + 600, attempt_seq=2)["state"] == "HELD"
    assert store.expire_due("ws_a", r["id"], now=r["expires_at"], attempt_seq=2)["state"] == "EXPIRED"
    assert store.expire_due("ws_a", r["id"], now=r["expires_at"] + 5, attempt_seq=2)["state"] == "EXPIRED"
    assert store.pool("ws_a", "098")["held"] == 0
    assert all_events(store, r["id"]).count("expired") == 1


def test_expiry_racing_a_hold_never_double_counts(store):
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 2, T)
    with pytest.raises(Conflict):  # hold at the deadline loses to expiry
        store.confirm("ws_a", r["id"], now=T + REPLY_SECONDS)
    store.reconcile(now=T + REPLY_SECONDS)
    p = store.pool("ws_a", "018")
    assert (p["held"], p["available"]) == (0, 2)
    assert all_events(store, r["id"]).count("expired") == 1


@pytest.mark.parametrize("legacy", [True, False])
def test_sweep_reaches_overdue_hold_after_historical_page(store, legacy):
    from warmhandoff.referrals import _dump

    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 2, T)
    store.confirm("ws_a", r["id"], hold_minutes=5, now=T + 1)
    if legacy:
        store.client.delete_item(TableName=store.table, Key=_dump({"pk": "WS#ws_a", "sk": f"HOLD#018#{r['id']}"}))
    for i in range(205):
        store.client.put_item(TableName=store.table, Item=_dump({
            "pk": "WS#ws_a", "sk": f"REF#000{i:03}", "state": "ARRIVED",
        }))
    assert store.sweep("ws_a", "018", now=T + 301) == 1
    assert store.pool("ws_a", "018")["held"] == 0


def test_an_action_prepared_before_expiry_cannot_commit_after_it(store):
    """Race: a confirm reads the referral while it is open, the scheduler expires it, then the confirm's write
    lands. The version condition must refuse it (the expires_at condition repeats the caller's own clock, so it
    cannot catch real elapsed time; mutation review, Phase 4)."""
    r = store.create("ws_a", INTAKE, OPTS, 0, now=T)
    sp(store, "018", 4, T)
    read = store._get_raw("ws_a", r["id"])  # the action's read, before the deadline
    store.expire_due("ws_a", r["id"], now=T + REPLY_SECONDS)  # scheduler fires at the deadline
    with pytest.raises(Conflict):
        store._tx([store._transition(read, "CANCELLED", T + REPLY_SECONDS - 1, open_required=True)])
    assert store.get("ws_a", r["id"], now=T + REPLY_SECONDS)["state"] == "EXPIRED"
