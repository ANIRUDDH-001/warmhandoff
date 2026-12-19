"""Fallback freshness against realistic snapshot sequences (F-01, D-48 as clarified by D-75).

Every snapshot here is derived from the sanitised 17 Dec fixture by the same transformations DUSIB's page
actually goes through: a new, empty date column appears at midnight IST; filings for that night arrive
later; individual cells are corrected; the page is re-fetched unchanged. Expected outcomes come from the
policy text, not from the implementation:

* an empty newest column, or a re-fetch with identical evidence, adds no evidence -> fallback allowed;
* the first filing for a newer night, or a change to the next option's own report -> stale;
* the 60-minute limit, and the decision's newest night ageing past MAX_SNAPSHOT_AGE_DAYS -> stale.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

from test_api import call, env, publish  # noqa: F401  (env is the moto fixture)

IST = timezone(timedelta(hours=5, minutes=30))
INTAKE = {"people": [{"category": "man", "needs": {"wheelchair": "no", "deaddiction": "no", "unwell": "no"}}],
          "pickup": {"lat": 28.6676, "lng": 77.2283}}
CONF = {"confirmed_suitability": True, "confirmed_capacity": True}


def at(day: int, hh: int, mm: int) -> float:
    return datetime(2026, 12, day, hh, mm, tzinfo=IST).timestamp()


@pytest.fixture
def base(env, monkeypatch):  # noqa: F811 (pytest fixture injection)
    """The published fixture snapshot (newest column 16 Dec, filed) and a clock we control."""
    assert publish()["status"] == "published"
    sid = env.client("dynamodb").get_item(TableName="t", Key={"pk": {"S": "CURRENT"}, "sk": {"S": "SNAPSHOT"}})
    sid = sid["Item"]["snapshot_id"]["S"]
    snap = json.loads(env.client("s3").get_object(Bucket="wh-test-bucket", Key=f"snapshots/{sid}.json")["Body"].read())
    clock = {"now": at(17, 14, 5)}
    monkeypatch.setattr(env.time, "time", lambda: clock["now"])
    return env, snap, clock


def serve(api, snap):
    api._snap.update({"checked": 1e12, "id": snap["snapshot_id"], "data": snap})


def with_empty_column(snap, night="2026-12-17", sid="empty-1", fetched="2026-12-17T18:39:00+00:00"):
    """What DUSIB's page looks like just after midnight: a new date column, no filings in it yet."""
    out = copy.deepcopy(snap)
    out["snapshot_id"], out["fetched_at"] = sid, fetched
    out["nights"] = out["nights"][1:] + [night]
    out["last_night"] = night
    for s in out["shelters"]:
        s["nights"] = [n for n in s["nights"] if n["night"] in out["nights"]] + [
            {"night": night, "count": None, "reported_at": None}]
    return out


def file_cell(snap, code, night, count, reported_at, sid):
    out = copy.deepcopy(snap)
    out["snapshot_id"] = sid
    for s in out["shelters"]:
        if s["code"] == code:
            for n in s["nights"]:
                if n["night"] == night:
                    n["count"], n["reported_at"] = count, reported_at
    return out


def start(api, snap, clock, when):
    """Search, refer to option 0, caretaker declines. Returns (referral id, decision, volunteer, caretaker)."""
    serve(api, snap)
    clock["now"] = when
    _, sess = call(api, "POST", "/sessions")
    vol = sess["token"]
    _, ct = call(api, "POST", "/sessions/caretaker", token=vol)
    s, dec = call(api, "POST", "/options", INTAKE, token=vol)
    assert s == 200 and len(dec["options"]) >= 3, dec
    s, ref = call(api, "POST", "/referrals", {"decision_id": dec["decision_id"], "choice": 0, **CONF,
                                              "confirm_code": dec["options"][0]["code"]},
                  token=vol, headers={"Idempotency-Key": f"key-{int(when)}"})
    assert s == 201, ref
    s, d = call(api, "POST", f"/caretaker/referrals/{ref['id']}/decline", {"reason": "full"}, token=ct["token"])
    assert s == 200 and d["state"] == "DECLINED", d
    return ref["id"], dec, vol, ct["token"]


def fallback(api, rid, code, vol):
    return call(api, "POST", f"/referrals/{rid}/fallback", {**CONF, "confirm_code": code}, token=vol)


def test_empty_newest_column_after_midnight_keeps_fallback(base):
    """The audited defect: 23:45 decision on the 16 Dec report, fallback at 00:15 after DUSIB adds an empty
    17 Dec column. Before the fix this returned 409 options_stale."""
    api, snap, clock = base
    rid, dec, vol, _ = start(api, snap, clock, at(17, 23, 45))
    serve(api, with_empty_column(snap))
    clock["now"] = at(18, 0, 15)
    s, r = fallback(api, rid, dec["options"][1]["code"], vol)
    assert s == 200, r
    assert r["state"] == "REQUESTED" and r["current"]["code"] == dec["options"][1]["code"]


def test_several_republished_empty_column_snapshots_keep_fallback(base):
    api, snap, clock = base
    rid, dec, vol, ct = start(api, snap, clock, at(17, 23, 50))
    serve(api, with_empty_column(snap, sid="empty-1"))
    clock["now"] = at(18, 0, 10)
    assert fallback(api, rid, dec["options"][1]["code"], vol)[0] == 200
    call(api, "POST", f"/caretaker/referrals/{rid}/decline", {"reason": "full"}, token=ct)
    serve(api, with_empty_column(snap, sid="empty-2", fetched="2026-12-17T21:39:00+00:00"))
    clock["now"] = at(18, 0, 40)
    s, r = fallback(api, rid, dec["options"][2]["code"], vol)
    assert s == 200, r
    assert r["tried"] == [o["code"] for o in dec["options"][:3]]  # each option tried once, in order


def test_first_filing_for_the_new_night_invalidates(base):
    api, snap, clock = base
    rid, dec, vol, _ = start(api, snap, clock, at(17, 23, 45))
    shown = {o["code"] for o in dec["options"]}
    other = next(s["code"] for s in snap["shelters"] if s["code"] not in shown)
    new = file_cell(with_empty_column(snap), other, "2026-12-17", 12, "2026-12-18T00:20:00+05:30", "first-filing")
    new["fetched_at"] = "2026-12-17T19:00:00+00:00"
    serve(api, new)
    clock["now"] = at(18, 0, 35)
    s, r = fallback(api, rid, dec["options"][1]["code"], vol)
    assert s == 409 and r["error"]["code"] == "options_stale" and r["error"]["detail"] == {"reason": "new_night"}
    # Search again still works and ranks on the new night.
    s, again = call(api, "POST", "/options", INTAKE, token=vol)
    assert s == 200 and again["latest_night"] == "2026-12-17"


def test_genuine_expiry_after_sixty_minutes(base):
    api, snap, clock = base
    rid, dec, vol, _ = start(api, snap, clock, at(17, 14, 5))
    clock["now"] = at(17, 15, 5) + 1
    s, r = fallback(api, rid, dec["options"][1]["code"], vol)
    assert s == 409 and r["error"]["detail"] == {"reason": "too_old"}
    clock["now"] = at(17, 15, 5)  # exactly 60 min is still inside the window (now - made > limit)
    assert fallback(api, rid, dec["options"][1]["code"], vol)[0] == 200


def test_correction_to_the_next_option_invalidates_but_not_to_others(base):
    api, snap, clock = base
    rid, dec, vol, ct = start(api, snap, clock, at(17, 14, 5))
    nxt = dec["options"][1]["code"]
    shown = {o["code"] for o in dec["options"]}
    other = next(s for s in snap["shelters"] if s["code"] not in shown and s["nights"][-1]["count"] is not None)
    # Same night, a different shelter's count corrected: no evidence about this option changed.
    serve(api, file_cell(snap, other["code"], other["nights"][-1]["night"], other["nights"][-1]["count"] + 1,
                         "2026-12-17T13:50:00+05:30", "other-corrected"))
    clock["now"] = at(17, 14, 20)
    assert fallback(api, rid, nxt, vol)[0] == 200
    # A second referral; this time the next option's own count is corrected the same night.
    rid, dec, vol, _ = start(api, snap, clock, at(17, 14, 30))
    nxt = dec["options"][1]["code"]
    row = next(s for s in snap["shelters"] if s["code"] == nxt)
    last = [n for n in row["nights"] if n["count"] is not None][-1]
    serve(api, file_cell(snap, nxt, last["night"], last["count"] + 3, "2026-12-17T13:55:00+05:30", "own-corrected"))
    clock["now"] = at(17, 14, 40)
    s, r = fallback(api, rid, nxt, vol)
    assert s == 409 and r["error"]["detail"] == {"reason": "shelter_changed"}


def test_retracted_option_report_invalidates(base):
    api, snap, clock = base
    rid, dec, vol, _ = start(api, snap, clock, at(17, 14, 5))
    nxt = dec["options"][1]["code"]
    row = next(s for s in snap["shelters"] if s["code"] == nxt)
    last = [n for n in row["nights"] if n["count"] is not None][-1]
    serve(api, file_cell(snap, nxt, last["night"], None, None, "retracted"))
    clock["now"] = at(17, 14, 20)
    s, r = fallback(api, rid, nxt, vol)
    assert s == 409 and r["error"]["detail"] == {"reason": "shelter_changed"}


def test_identical_refetch_keeps_fallback(base):
    api, snap, clock = base
    rid, dec, vol, _ = start(api, snap, clock, at(17, 14, 5))
    again = copy.deepcopy(snap)
    again["snapshot_id"], again["fetched_at"] = "refetch", "2026-12-17T11:30:00+00:00"
    serve(api, again)
    clock["now"] = at(17, 14, 50)
    assert fallback(api, rid, dec["options"][1]["code"], vol)[0] == 200


def test_report_ageing_past_the_limit_at_midnight_invalidates(base):
    """Decision at 23:50 on 18 Dec: the 16 Dec report is 2 days old, still usable. At 00:10 on 19 Dec it is
    3 days old (> MAX_SNAPSHOT_AGE_DAYS), so the ranking it produced no longer holds."""
    api, snap, clock = base
    rid, dec, vol, _ = start(api, snap, clock, at(18, 23, 50))
    assert dec["options"][0]["evidence"]["tier"] == "A"  # reported last night: not stale at decision time
    clock["now"] = at(19, 0, 10)
    s, r = fallback(api, rid, dec["options"][1]["code"], vol)
    assert s == 409 and r["error"]["detail"] == {"reason": "report_too_old"}


def test_exhaustion_after_every_option(base):
    api, snap, clock = base
    rid, dec, vol, ct = start(api, snap, clock, at(17, 14, 5))
    for i in range(1, len(dec["options"])):
        assert fallback(api, rid, dec["options"][i]["code"], vol)[0] == 200
        call(api, "POST", f"/caretaker/referrals/{rid}/decline", {"reason": "full"}, token=ct)
    s, r = fallback(api, rid, dec["options"][0]["code"], vol)
    assert s == 409 and r["error"]["code"] == "options_exhausted"
