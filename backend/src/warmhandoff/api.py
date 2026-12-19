"""HTTP API (API Gateway HTTP API, payload v2) for WarmHandoff.

Public, read-only:   GET /health, GET /city, GET /shelters/{code}, GET /insights
Sessions:            POST /sessions (volunteer), POST /sessions/caretaker
Volunteer:           POST /options, POST /allocation/explore, POST /referrals,
                     GET /referrals, GET /referrals/{id},
                     POST /referrals/{id}/cancel | /fallback | /extend
Caretaker (simulated in the demo):
                     GET /caretaker/referrals, PUT /caretaker/places/{code},
                     POST /caretaker/referrals/{id}/confirm | /decline | /arrived | /extend

Errors are JSON: {"error": {"code": ..., "message": ...}}. Logs never contain
intake details, notes, tokens or pickup points.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import time
from datetime import date, datetime, timezone
from typing import Any

from . import auth
from .domain.history import DELHI, city_summary, filing_time, last_report, night_json, snapshot_facts, timestamp, window
from .domain.insights import analyze
from .domain.ranking import (IST, MAX_SNAPSHOT_AGE_DAYS, Decision, NightCount, ShelterFacts, StraightLineRouter, decide,
                             evidence, evidence_group, latest_reported_night)
from .domain.suitability import Category, Person
from .referrals import DECLINE_REASONS, MAX_PLACES, Busy, Confirmation, Conflict, NotFound, Replay, Store, _dump, request_hash

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_PEOPLE = 8
NEEDS = ("wheelchair", "deaddiction", "unwell")
POLICY_VERSION = "2026-12-18.p1"  # D-40 ranking and D-44/D-45 suitability, bounded search lineage
LEGACY_REASONS = {v: k for k, v in DECLINE_REASONS.items()} | {"Doesn't suit this group": "cannot_take_group"}
TRI = ("yes", "no", "unknown")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.retry_after = retry_after


# ---------- AWS clients and caches (per container) ----------

_clients: dict[str, Any] = {}


def client(name: str):
    if name not in _clients:
        import boto3
        from botocore.config import Config

        cfg = (Config(connect_timeout=1, read_timeout=3, retries={"total_max_attempts": 1, "mode": "standard"})
               if name == "geo-routes" else Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 2, "mode": "standard"}))
        _clients[name] = boto3.client(name, config=cfg)
    return _clients[name]


_snap: dict[str, Any] = {"checked": 0.0, "id": None, "data": None}
_insight_cache: tuple[dict, dict] | None = None


def current_snapshot(now: float) -> dict:
    """The published snapshot; pointer re-checked at most once a minute."""
    if _snap["data"] is None or now - _snap["checked"] > 60:
        r = client("dynamodb").get_item(TableName=os.environ["TABLE"],
                                        Key={"pk": {"S": "CURRENT"}, "sk": {"S": "SNAPSHOT"}})
        _snap["checked"] = now
        if "Item" not in r:
            if _snap["data"] is None:
                raise ApiError(503, "no_data", "No DUSIB report has been loaded yet.")
            return _snap["data"]
        sid = r["Item"]["snapshot_id"]["S"]
        if sid != _snap["id"]:
            body = client("s3").get_object(Bucket=os.environ["BUCKET"], Key=f"snapshots/{sid}.json")["Body"].read()
            _snap["id"], _snap["data"] = sid, json.loads(body)
    return _snap["data"]


def ingest_status() -> dict | None:
    r = client("dynamodb").get_item(TableName=os.environ["TABLE"], Key={"pk": {"S": "INGEST"}, "sk": {"S": "LAST"}})
    if "Item" not in r:
        return None
    i = r["Item"]
    return {"ok": i["ok"]["BOOL"], "at": int(i["at"]["N"]),
            "message": i["message"]["S"] if i["ok"]["BOOL"] else "The last fetch failed; showing the previous report."}


def store() -> Store:
    return Store(client("dynamodb"), os.environ["TABLE"], schedule=schedule_expiry)


# Request quotas (D-77). Fixed windows: (bucket, seconds, limit). Checked in order, most specific first, each an
# atomic single-item conditional update (no transaction, so a busy shared counter never conflicts). A request
# refused by its source or workspace bucket consumes nothing further; one refused by the global ceiling has
# used one unit of its source budget (conservative). "routing" is the paid Amazon Location budget: soft, the
# search falls back to labelled straight-line estimates instead of failing.
QUOTAS: dict[str, tuple[tuple[str, int, int], ...]] = {
    "sessions": (("source", 600, 20), ("global", 600, 300)),
    "options": (("source", 600, 60), ("workspace", 60, 10), ("global", 3600, 3000)),
    "allocation": (("source", 60, 30), ("workspace", 60, 10), ("global", 60, 600)),
    "routing": (("global", 3600, 300),),
}


def source_bucket(source_ip: Any) -> str:
    """The network a request came from, as API Gateway saw it (``requestContext.http.sourceIp``; client
    forwarding headers are never read). IPv6 is grouped by /64, the smallest block one subscriber usually
    holds. Anything missing or malformed shares one strict bucket rather than escaping the limit."""
    import ipaddress

    try:
        ip = ipaddress.ip_address(str(source_ip).strip()) if source_ip else None
    except ValueError:
        ip = None
    if ip is None:
        return "unknown"
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address) if ip.version == 6 else str(ip)


def _quota_key(action: str, scope: str, value: str, window: int) -> str:
    """Workspaces are random and short-lived already. A source address is never stored: its key is an HMAC
    over the address and the window, so keys cannot be linked across windows and expire with their TTL."""
    if scope != "source":
        return f"QUOTA#{action}#{value}"
    digest = hmac.new(auth.signing_key(), f"quota|{action}|{value}|{window}".encode(), hashlib.sha256).hexdigest()
    return f"QUOTA#{action}#src#{digest[:20]}"


def take_quota(action: str, now: float, workspace: str | None = None, source: str | None = None,
               soft: bool = False) -> bool:
    """Count one request against every bucket of ``action``. Raises 429 with Retry-After (or returns False
    when ``soft``) as soon as a bucket is full. TTL only cleans up expired counters; windows are explicit."""
    st = store()
    for scope, period, limit in QUOTAS[action]:
        value = {"global": "global", "workspace": workspace, "source": source_bucket(source)}[scope]
        if value is None:
            continue
        window = int(now) // period * period
        try:
            st.client.update_item(
                TableName=st.table, Key=_dump({"pk": _quota_key(action, scope, value, window), "sk": str(window)}),
                UpdateExpression="SET #n = if_not_exists(#n, :zero) + :one, #ttl = :ttl",
                ConditionExpression="attribute_not_exists(#n) OR #n < :limit",
                ExpressionAttributeNames={"#n": "count", "#ttl": "ttl"},
                ExpressionAttributeValues=_dump({":zero": 0, ":one": 1, ":limit": limit,
                                                 ":ttl": window + period + 3600}))
        except st.client.exceptions.ConditionalCheckFailedException as e:
            log.info(json.dumps({"event": "rate_limit", "action": action, "bucket": scope}))
            if soft:
                return False
            raise ApiError(429, "rate_limit", "Too many requests. Try again after the limit resets.",
                           window + period - int(now)) from e
    return True


def schedule_expiry(ws: str, rid: str, at: int, seq: int = 1) -> None:
    """One-time backstop schedule; deletes itself after it runs (minute precision)."""
    if not os.environ.get("EXPIRY_ARN"):
        return
    fire = datetime.fromtimestamp((at // 60 + 1) * 60, timezone.utc)
    sch = client("scheduler")
    try:
        sch.create_schedule(
            Name=f"wh-{rid}-{seq}-{at}"[:64],
            GroupName=os.environ.get("SCHEDULE_GROUP", "default"),
            ScheduleExpression=f"at({fire.strftime('%Y-%m-%dT%H:%M:%S')})",
            ScheduleExpressionTimezone="UTC",
            FlexibleTimeWindow={"Mode": "OFF"},
            ActionAfterCompletion="DELETE",
            Target={"Arn": os.environ["EXPIRY_ARN"], "RoleArn": os.environ["SCHEDULER_ROLE_ARN"],
                    "Input": json.dumps({"ws": ws, "rid": rid, "attempt_seq": seq, "at": at}),
                    "RetryPolicy": {"MaximumRetryAttempts": 2}},
        )
    except sch.exceptions.ConflictException:
        pass  # the same deadline is already scheduled (retry of the same action)


class LocationRouter:
    """Amazon Location road times for the shortlist only (≤ 8 destinations)."""

    def legs(self, origin, dests):
        from .domain.ranking import Leg

        start = time.monotonic()
        try:
            r = client("geo-routes").calculate_route_matrix(
                Origins=[{"Position": [origin[1], origin[0]]}],
                Destinations=[{"Position": [d[1], d[0]]} for d in dests],
                RoutingBoundary={"Unbounded": True}, TravelMode="Car",
            )
            cells = r["RouteMatrix"][0]
            if len(cells) != len(dests):
                raise ValueError("incomplete matrix")
        except Exception as e:
            log.warning(json.dumps({"event": "routing_fallback", "category": type(e).__name__,
                                    "ms": int((time.monotonic() - start) * 1000)}))
            return [None] * len(dests)
        out = []
        for cell in cells:
            try:
                distance, duration = float(cell["Distance"]), float(cell["Duration"])
                if "Error" in cell or not all(math.isfinite(x) and x >= 0 for x in (distance, duration)):
                    raise ValueError
                out.append(Leg(distance, duration, "road"))
            except (KeyError, TypeError, ValueError):
                out.append(None)
        log.info(json.dumps({"event": "routing", "destinations": len(dests), "fallback": out.count(None),
                             "ms": int((time.monotonic() - start) * 1000)}))
        return out


def router():
    return LocationRouter() if os.environ.get("ROUTING", "location") == "location" else StraightLineRouter()


# ---------- snapshot views ----------


def _facts(s: dict, cutoff: datetime | None) -> ShelterFacts:
    nights = []
    for n in s["nights"]:
        observed = datetime.fromisoformat(n["night"]).date()
        nights.append(NightCount(observed, n["count"], filing_time(n.get("reported_at"), observed, cutoff)))
    return ShelterFacts(
        s["code"], s["name"], s["type"], s["capacity"], s["lat"], s["lng"],
        tuple(nights),
    )


def _meta(snap: dict) -> dict:
    return {"snapshot_id": snap["snapshot_id"], "page_generated_at": snap["page_generated_at"],
            "fetched_at": snap["fetched_at"], "last_night": snap["last_night"], "source": snap["source"]}


def city(now: float) -> dict:
    snap = current_snapshot(now)
    days = window(snap)
    facts = snapshot_facts(snap, days)
    rows = {s["code"]: s for s in snap["shelters"]}
    return {
        **_meta(snap), "summary": city_summary(facts, days), "ingest": ingest_status(),
        "shelters": [{
            "code": s.code, "name": s.name, "type": s.shelter_type, "capacity": s.capacity,
            "lat": s.lat, "lng": s.lng, "labels": rows[s.code]["labels"], "last": last_report(s),
            "last_night_count": s.nights[-1].count if days else None,
            "last_night_reported_at": night_json(s.nights[-1])["reported_at"] if days else None,
            "observed_nights": sum(n.count is not None for n in s.nights),
        } for s in facts],
    }


def shelter(code: str, now: float) -> dict:
    snap = current_snapshot(now)
    rows = [x for x in snap["shelters"] if x["code"] == code]
    if not rows:
        raise ApiError(404, "not_found", "No shelter with that code.")
    facts, = snapshot_facts({**snap, "shelters": rows}, window(snap))
    return {**_meta(snap), "shelter": {
        "code": facts.code, "name": facts.name, "type": facts.shelter_type, "capacity": facts.capacity,
        "lat": facts.lat, "lng": facts.lng, "coord_source": rows[0]["coord_source"],
        "labels": rows[0]["labels"], "nights": [night_json(n) for n in facts.nights],
    }, "last": last_report(facts)}


def insights(now: float) -> dict:
    global _insight_cache
    snap = current_snapshot(now)
    cached = _insight_cache
    if cached is not None and cached[0] is snap:
        results = cached[1]
    else:
        results = analyze(snap)
        _insight_cache = (snap, results)
    latest = results["latest_timestamped_night"]
    today = datetime.fromtimestamp(now, IST).date()
    stale = latest is None or (today - date.fromisoformat(latest)).days > MAX_SNAPSHOT_AGE_DAYS
    return {**_meta(snap), **results, "schema_version": 1, "stale": stale, "ingest": ingest_status()}


# ---------- intake ----------


def _only(body: dict, allowed: set[str], where: str = "request") -> None:
    extra = sorted(set(body) - allowed)
    if extra:
        raise ApiError(400, "unexpected_field", f"Unexpected field in {where}: {extra[0][:40]}")


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def parse_intake(body: dict) -> dict:
    _only(body, {"people", "pickup", "note", "after_referral"})
    people = body.get("people")
    if not isinstance(people, list) or not 1 <= len(people) <= MAX_PEOPLE:
        raise ApiError(400, "invalid_people", f"Add between 1 and {MAX_PEOPLE} people.")
    cats = {c.value for c in Category}
    clean_people = []
    for p in people:
        if not isinstance(p, dict) or p.get("category") not in cats:
            raise ApiError(400, "invalid_person", "Each person needs a category (or 'not disclosed').")
        _only(p, {"category", "needs"}, "person")
        needs = p.get("needs") or {}
        if not isinstance(needs, dict):
            raise ApiError(400, "invalid_need", "needs must be an object.")
        _only(needs, set(NEEDS), "needs")
        cp = {"category": p["category"]}
        for n in NEEDS:
            v = needs.get(n, "unknown")
            if v not in TRI:
                raise ApiError(400, "invalid_need", f"{n} must be yes, no or unknown.")
            cp[n] = v
        clean_people.append(cp)
    pick = body.get("pickup") or {}
    if not isinstance(pick, dict) or any(isinstance(pick.get(k), bool) for k in ("lat", "lng")):
        raise ApiError(400, "invalid_pickup", "Choose a pickup point on the map.")
    try:
        lat, lng = float(pick["lat"]), float(pick["lng"])
    except (KeyError, TypeError, ValueError) as e:
        raise ApiError(400, "invalid_pickup", "Choose a pickup point on the map.") from e
    if not (DELHI[0] <= lat <= DELHI[1] and DELHI[2] <= lng <= DELHI[3]):
        raise ApiError(400, "outside_delhi", "The pickup point must be inside Delhi.")
    # No free text is accepted (D-30): a "note" field, if sent, is ignored and never stored.
    return {
        "people": clean_people, "group_size": len(clean_people),
        "pickup": {"lat": round(lat, 3), "lng": round(lng, 3)},  # ~100 m
    }


def group_of(intake: dict) -> list[Person]:
    return [Person(Category(p["category"]), wheelchair=p["wheelchair"] == "yes",
                   deaddiction=p["deaddiction"] == "yes", unwell=p["unwell"] == "yes") for p in intake["people"]]


def options(ws: str, body: dict, now: float) -> dict:
    intake = parse_intake(body)
    snap = current_snapshot(now)
    pickup = (intake["pickup"]["lat"], intake["pickup"]["lng"])
    excluded, exclusion_start = _already_asked(ws, body.get("after_referral"), snap, now, intake)
    cutoff = timestamp(snap["fetched_at"])
    chosen = router()
    paused = isinstance(chosen, LocationRouter) and not take_quota("routing", now, soft=True)
    d = decide([_facts(s, cutoff) for s in snap["shelters"]], group_of(intake), pickup,
               datetime.fromtimestamp(now, timezone.utc), router=StraightLineRouter() if paused else chosen,
               excluded_codes=frozenset(excluded))
    out = decision_json(d)
    if paused:
        out["notes"].append("Road times are paused for now; travel times are straight-line estimates.")
    if excluded:
        names = {s["code"]: s["name"] for s in snap["shelters"]}
        out["set_aside"] = [{"code": c, "name": names.get(c, c), "reason": "Already asked for this group tonight"}
                            for c in excluded] + out["set_aside"]
        out["set_aside_count"] += len(excluded)
        out["notes"].append("Shelters already asked for this group are left out for up to an hour, or until the report changes.")
    approx = {s["code"] for s in snap["shelters"] if s.get("coord_source") == "geocoded"}
    for o in out["options"]:
        o["approx_location"] = o["code"] in approx
    unknown_needs = sorted({n for p in intake["people"] for n in NEEDS if p[n] == "unknown"})
    if "wheelchair" in unknown_needs:
        out["notes"].append("Ask whether anyone needs step-free access before you call.")
    receipt = {"policy_version": POLICY_VERSION, "snapshot_id": snap["snapshot_id"],
               "page_generated_at": snap["page_generated_at"], "fetched_at": snap["fetched_at"],
               "latest_night": out["latest_night"], "decision_time": out["decision_time"], "routing": out["routing"],
               "outcome": out["outcome"], "candidates": [o["code"] for o in out["options"]],
               "unverified_nearby": [a["code"] for a in out["unverified_nearby"]], "excluded": sorted(excluded),
               "exclusion_start": exclusion_start,
               "notes": out["notes"]}
    saved = store().save_decision(ws, intake, [referral_option(o) for o in out["options"]], out["outcome"], now,
                                  receipt=receipt)
    out["policy_version"] = POLICY_VERSION
    return {**_meta(snap), "intake": intake, "decision_id": saved["id"], "decision_expires_at": saved["expires_at"], **out}


def evidence_basis(snap: dict, now: float) -> tuple[dict[str, ShelterFacts], str | None, bool]:
    """The evidence a decision made at ``now`` on ``snap`` stands on: each shelter's facts, the newest night
    with any filing (an empty newest page column adds nothing, D-75) and whether that night is too old."""
    cutoff = timestamp(snap["fetched_at"])
    facts = {s["code"]: _facts(s, cutoff) for s in snap["shelters"]}
    at = datetime.fromtimestamp(now, timezone.utc)
    latest = latest_reported_night(list(facts.values()), at)
    return facts, (latest.isoformat() if latest else None), _too_old(latest, at)


def _too_old(latest: date | None, at: datetime) -> bool:
    return latest is None or (at.astimezone(IST).date() - latest).days > MAX_SNAPSHOT_AGE_DAYS


EVIDENCE_KEYS = ("name", "capacity", "evidence_tier", "evidence_group", "had_room", "last_count", "last_night",
                 "last_reported_at")


def option_evidence(f: ShelterFacts, latest: str | None, stale: bool, now: float, group_size: int) -> dict:
    """The stored-option fields that depend on the report, recomputed now, in the shape ``referral_option`` keeps."""
    e = evidence(f, None if stale or latest is None else date.fromisoformat(latest),
                 datetime.fromtimestamp(now, timezone.utc), group_size)
    return {"name": f.name, "capacity": f.capacity, "evidence_tier": e.tier.name, "evidence_group": evidence_group(e),
            "had_room": e.had_room, "last_count": e.last_count,
            "last_night": e.last_night.isoformat() if e.last_night else None,
            "last_reported_at": e.last_reported_at.isoformat() if e.last_reported_at else None}


def stale_reason(receipt: dict, option: dict, group_size: int, snap: dict, now: float) -> str | None:
    """Why a stored option no longer stands on the published evidence, or None if it still does (D-75).

    * ``new_night``: a filing now exists for a newer night than the one the decision ranked against;
    * ``report_too_old``: the decision's newest night has since aged past MAX_SNAPSHOT_AGE_DAYS;
    * ``shelter_changed``: this shelter's own report (count, filing time, capacity or name) differs, or it
      is no longer listed.
    A republished snapshot whose only change is an empty new date column, or filings for other shelters on
    the same night, leaves the option standing: it adds no evidence about this option."""
    facts, latest, stale = evidence_basis(snap, now)
    if latest != receipt.get("latest_night"):
        return "new_night"
    try:
        stale_then = _too_old(date.fromisoformat(latest) if latest else None,
                              datetime.fromisoformat(receipt["decision_time"]))
    except (KeyError, TypeError, ValueError):
        return "no_receipt"
    if stale and not stale_then:
        return "report_too_old"
    f = facts.get(option.get("code"))
    if f is None:
        return "shelter_changed"
    now_ev = option_evidence(f, latest, stale, now, group_size)
    if any(option.get(k) != now_ev[k] for k in EVIDENCE_KEYS):
        return "shelter_changed"
    return None


def _already_asked(ws: str, rid: Any, snap: dict, now: float, intake: dict) -> tuple[list[str], int]:
    """Shelters tried in the volunteer's previous referral, left out of a new search while no newer DUSIB
    reported night exists (so the volunteer is not sent straight back to shelters that just declined or didn't reply)."""
    if rid is None:
        return [], int(now)
    if not isinstance(rid, str) or not re.fullmatch(r"ref_[\w-]{6,20}", rid):
        raise ApiError(400, "invalid_referral", "after_referral must be a referral id.")
    r = store().get(ws, rid, now, with_events=False)  # NotFound -> 404; workspace-scoped
    receipt = r.get("receipt") or {}
    started = int(receipt.get("exclusion_start", r["created_at"]))
    if r["intake"] != intake or now - started > 3600 or r["state"] not in ("DECLINED", "EXPIRED", "CANCELLED"):
        return [], int(now)
    if receipt.get("snapshot_id") != snap["snapshot_id"] and evidence_basis(snap, now)[1] != receipt.get("latest_night"):
        return [], int(now)  # a newer reported night: everyone is back in (an empty new column is not one, D-75)
    return sorted(set(receipt.get("excluded", [])) | set(r.get("tried", [r["current"]["code"]]))), started


def referral_option(o: dict) -> dict:
    """What a referral keeps about an option: server facts only, copied from the decision."""
    unknown = [c["reason"] for c in o["suitability"]["checks"] if c["verdict"] == "unknown"]
    return {"code": o["code"], "name": o["name"], "lat": o["lat"], "lng": o["lng"],
            "eta_s": o["travel"]["seconds"], "travel_source": o["travel"]["source"],
            "evidence_tier": o["evidence"]["tier"], "evidence_group": o["evidence_group"],
            "had_room": o["evidence"]["had_room"], "last_count": o["evidence"]["last_count"],
            "last_night": o["evidence"]["last_night"], "last_reported_at": o["evidence"]["last_reported_at"],
            "capacity": o["capacity"], "suitability": o["suitability"]["verdict"],
            "checks": o["suitability"]["checks"],
            "needs_confirmation": o["suitability"]["verdict"] == "unknown", "to_confirm": unknown,
            "needs_capacity_confirmation": o["evidence_group"] != 0,
            "approx_location": o["approx_location"]}


def decision_json(d: Decision) -> dict:
    def ev(e):
        return {"tier": e.tier.name, "last_count": e.last_count,
                "last_night": e.last_night.isoformat() if e.last_night else None,
                "last_reported_at": e.last_reported_at.isoformat() if e.last_reported_at else None,
                "over_capacity_recently": e.over_capacity_recently, "had_room": e.had_room}

    return {
        "outcome": d.outcome.value, "decision_time": d.decision_time.isoformat(),
        "latest_night": d.latest_night.isoformat() if d.latest_night else None,
        "routing": d.routing, "notes": list(d.notes),
        "options": [{
            "rank": o.rank, "code": o.shelter.code, "name": o.shelter.name, "type": o.shelter.shelter_type,
            "capacity": o.shelter.capacity, "lat": o.shelter.lat, "lng": o.shelter.lng,
            "suitability": {"verdict": o.suitability.verdict.value,
                            "checks": [{"subject": c.subject, "verdict": c.verdict.value, "reason": c.reason}
                                       for c in o.suitability.checks]},
            "evidence": ev(o.evidence), "evidence_group": o.evidence_group,
            "needs_capacity_confirmation": o.evidence_group != 0,
            "travel": {"meters": round(o.leg.meters), "seconds": round(o.leg.seconds), "source": o.leg.source},
        } for o in d.options],
        "set_aside": [{"code": x.shelter.code, "name": x.shelter.name, "reason": x.reason} for x in d.set_aside[:40]],
        "set_aside_count": len(d.set_aside),
        "no_location_count": len(d.no_location),
        # Nearer than the first option but with no report showing spare beds last night: call to check, never "available".
        "unverified_nearby": [{"code": a.shelter.code, "name": a.shelter.name, "suitability": a.suitability.verdict.value,
                               "evidence": ev(a.evidence), "straight_m": round(a.straight_m)} for a in d.unverified_nearby],
    }


# ---------- referrals ----------

_STRIP = ("pk", "sk", "ttl", "workspace")


def ref_view(r: dict, now: float) -> dict:
    out = {k: v for k, v in r.items() if k not in _STRIP}
    out["server_time"] = int(now)
    if r["state"] in ("REQUESTED", "HELD"):
        out["seconds_left"] = max(0, int(r["expires_at"] - now))
        eta = (r.get("current") or {}).get("eta_s")
        if r["state"] == "HELD" and eta is not None:
            out["arrival_after_hold"] = now + eta > r["expires_at"]
    return out


def _confirmation(body: dict) -> Confirmation:
    code = body.get("confirm_code")
    if code is not None and (not isinstance(code, str) or not re.fullmatch(r"[0-9A-Za-z]{1,6}", code)):
        raise ApiError(400, "invalid_confirmation", "confirm_code must be a shelter code.")
    for k in ("confirmed_suitability", "confirmed_capacity"):
        if k in body and not isinstance(body[k], bool):
            raise ApiError(400, "invalid_confirmation", f"{k} must be true or false.")
    return Confirmation(code, body.get("confirmed_suitability") is True, body.get("confirmed_capacity") is True)


def create_referral(ws: str, body: dict, now: float, idem_key: str) -> dict:
    """Create a referral from a recommendation this session received (never from client-sent options).

    Order matters: shape checks, then the idempotency lookup (same key + same request returns the original
    referral even after the recommendation expired), then everything that changes with time."""
    _only(body, {"decision_id", "choice", "confirmed_suitability", "confirmed_capacity", "confirm_code"})
    did = body.get("decision_id")
    if not isinstance(did, str) or not re.fullmatch(r"dec_[\w-]{6,20}", did):
        raise ApiError(400, "invalid_decision", "Send the decision_id from your search.")
    choice = body.get("choice", 0)
    if not _int(choice):
        raise ApiError(400, "invalid_choice", "choice must be an option index.")
    conf = _confirmation(body)
    req_hash = request_hash({"decision_id": did, "choice": choice, "confirm_code": conf.code,
                             "suitability": conf.suitability, "capacity": conf.capacity})
    st = store()
    st.idem_lookup(ws, idem_key, req_hash)
    d = st.load_decision(ws, did, now)
    if not d["options"]:
        raise ApiError(409, "no_options", "This search found no shelter to request. Search again or contact DUSIB.")
    return ref_view(st.create(ws, d["intake"], d["options"], choice, now, idem_key=idem_key, req_hash=req_hash,
                              confirm=conf, decision_id=did, receipt=d.get("receipt"),
                              decision_created_at=d["created_at"]), now)


# ---------- routing ----------

_ROUTES = [
    ("GET", r"/health", "health"),
    ("GET", r"/city", "city"),
    ("GET", r"/insights", "insights"),
    ("GET", r"/shelters/(?P<code>[0-9A-Za-z]{1,6})", "shelter"),
    ("POST", r"/sessions", "session"),
    ("POST", r"/sessions/caretaker", "caretaker_session"),
    ("POST", r"/options", "options"),
    ("POST", r"/allocation/explore", "allocation"),
    ("POST", r"/referrals", "create"),
    ("GET", r"/referrals", "list"),
    ("GET", r"/referrals/(?P<rid>ref_[\w-]{6,20})", "get"),
    ("GET", r"/referrals/(?P<rid>ref_[\w-]{6,20})/events", "events"),
    ("POST", r"/referrals/(?P<rid>ref_[\w-]{6,20})/(?P<act>cancel|fallback|extend)", "vol_action"),
    ("GET", r"/caretaker/referrals", "ct_list"),
    ("PUT", r"/caretaker/places/(?P<code>[0-9A-Za-z]{1,6})", "ct_places"),
    ("POST", r"/caretaker/referrals/(?P<rid>ref_[\w-]{6,20})/(?P<act>confirm|decline|arrived|extend)", "ct_action"),
]


def route(method: str, path: str, headers: dict, body: dict, now: float, query: dict | None = None,
          source: str | None = None) -> tuple[int, dict]:
    for m, pattern, name in _ROUTES:
        match = re.fullmatch(pattern, path)
        if match and m == method:
            return dispatch(name, match.groupdict(), headers, body, now, query or {}, source)
    raise ApiError(404, "not_found", "No such endpoint.")


def _session(headers: dict, role: str) -> auth.Session:
    h = headers.get("authorization", "")
    token = h[7:] if h.lower().startswith("bearer ") else None
    try:
        return auth.verify(token, role)
    except auth.AuthError as e:
        raise ApiError(401, "unauthorised", str(e)) from e


def _page_cursor(scope: str, sk: str | None) -> str | None:
    if not sk:
        return None
    data = base64.urlsafe_b64encode(sk.encode()).decode().rstrip("=")
    signature = hmac.new(auth.signing_key(), f"page:{scope}:{data}".encode(), hashlib.sha256).hexdigest()
    return f"{data}.{signature}"


def _page_params(query: dict, scope: str, prefix: str) -> tuple[int, str | None]:
    try:
        limit = int(query.get("limit", 50))
        if not 1 <= limit <= 100 or set(query) - {"limit", "cursor"}:
            raise ValueError
        cursor = query.get("cursor")
        if cursor is None:
            return limit, None
        if not isinstance(cursor, str) or len(cursor) > 250:
            raise ValueError
        data, _ = cursor.split(".", 1)
        sk = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode()
        if not sk.startswith(prefix) or not hmac.compare_digest(cursor, _page_cursor(scope, sk) or ""):
            raise ValueError
        return limit, sk
    except (ValueError, TypeError, UnicodeError) as e:
        raise ApiError(400, "invalid_page", "Invalid page limit or cursor.") from e


def dispatch(name: str, p: dict, headers: dict, body: dict, now: float, query: dict | None = None,
             source: str | None = None) -> tuple[int, dict]:
    if name == "health":
        return 200, {"ok": True, "time": int(now)}
    if name == "city":
        return 200, city(now)
    if name == "insights":
        return 200, insights(now)
    if name == "shelter":
        return 200, shelter(p["code"], now)
    if name == "session":
        take_quota("sessions", now, source=source)
        ws = auth.new_workspace()
        return 201, {"token": auth.issue(ws, "volunteer"), "workspace": ws, "role": "volunteer"}
    if name == "caretaker_session":
        s = _session(headers, "volunteer")
        return 201, {"token": auth.issue(s.workspace, "caretaker"), "workspace": s.workspace, "role": "caretaker",
                     "simulated": True}
    if name == "options":
        ws = _session(headers, "volunteer").workspace
        take_quota("options", now, ws, source)
        return 200, options(ws, body, now)
    if name == "allocation":
        from .allocation_api import explore

        ws = _session(headers, "volunteer").workspace
        if query:
            raise ApiError(400, "invalid_query", "Allocation requests accept a JSON body only.")
        take_quota("allocation", now, ws, source)
        return 200, explore(ws, body, now)

    st = store()
    if name in ("create", "list", "get", "events", "vol_action"):
        ws = _session(headers, "volunteer").workspace
        if name == "create":
            key = headers.get("idempotency-key", "")
            if not re.fullmatch(r"[\w-]{8,64}", key):
                raise ApiError(400, "idempotency_key", "Send an Idempotency-Key header.")
            try:
                return 201, create_referral(ws, body, now, key)
            except Replay as e:
                return 200, ref_view(st.get(ws, e.rid, now), now)
        if name == "list":
            limit, after = _page_params(query or {}, f"{ws}:volunteer", "REF#")
            refs, cursor = st.list_page(ws, limit, after, now)
            return 200, {"referrals": [ref_view(r, now) for r in refs], "server_time": int(now),
                         "next_cursor": _page_cursor(f"{ws}:volunteer", cursor)}
        if name == "events":
            scope = f"{ws}:{p['rid']}:events"
            limit, after = _page_params(query or {}, scope, "EV#")
            events, cursor = st.events_page(ws, p["rid"], limit, after)
            return 200, {"events": events, "next_cursor": _page_cursor(scope, cursor)}
        if name == "get":
            return 200, ref_view(st.get(ws, p["rid"], now), now)
        if p["act"] == "fallback":
            _only(body, {"confirmed_suitability", "confirmed_capacity", "confirm_code"})
            snap = current_snapshot(now)
            r = st.fallback(ws, p["rid"], now=now, confirm=_confirmation(body),
                            still_valid=lambda item, option: stale_reason(
                                item.get("receipt") or {}, option, item["intake"]["group_size"], snap, now))
        else:
            _only(body, set())
            r = {"cancel": st.cancel, "extend": st.request_extension}[p["act"]](ws, p["rid"], now=now)
        return 200, ref_view(r, now)

    ws = _session(headers, "caretaker").workspace
    if name == "ct_list":
        scope = f"{ws}:caretaker"
        limit, after = _page_params(query or {}, scope, "REF#")
        page, cursor = st.list_page(ws, limit, after, now)
        refs = [ref_view(r, now) for r in page]
        return 200, {"referrals": refs, "pools": st.pools(ws, now), "simulated": True, "server_time": int(now),
                     "decline_reasons": DECLINE_REASONS, "next_cursor": _page_cursor(scope, cursor)}
    if name == "ct_places":
        _only(body, {"free", "version"})
        free, ver = body.get("free"), body.get("version")
        if not _int(free):
            raise ApiError(400, "invalid_places", "free must be a whole number.")
        if not _int(ver) or ver < 0:
            raise ApiError(400, "invalid_version", "Send the pool version you started editing from (0 if none).")
        sh = next((x for x in current_snapshot(now)["shelters"] if x["code"] == p["code"]), None)
        if sh is None:
            raise ApiError(404, "not_found", "No shelter with that code.")
        limit = sh["capacity"] if sh["capacity"] and sh["capacity"] > 0 else MAX_PLACES
        return 200, {"pool": st.set_places(ws, p["code"], free, expected_version=ver, now=now, limit=limit),
                     "simulated": True}
    rid, act = p["rid"], p["act"]
    if act == "confirm":
        _only(body, {"hold_minutes"})
        minutes = body.get("hold_minutes", 30)
        if not _int(minutes):
            raise ApiError(400, "invalid_minutes", "hold_minutes must be a whole number.")
        r = st.confirm(ws, rid, minutes, now)
    elif act == "decline":
        _only(body, {"reason"})
        reason = body.get("reason")
        reason = LEGACY_REASONS.get(reason, reason) if isinstance(reason, str) else None
        if reason not in DECLINE_REASONS:
            raise ApiError(400, "invalid_reason", "reason must be one of: " + ", ".join(DECLINE_REASONS))
        r = st.decline(ws, rid, reason, now)
    elif act == "arrived":
        _only(body, set())
        r = st.arrived(ws, rid, now)
    else:
        _only(body, set())
        r = st.grant_extension(ws, rid, now)
    return 200, ref_view(r, now)


MAX_BODY = 20_000
MAX_DEPTH = 8  # the deepest valid request (allocation: body > groups > group > people > person > needs) is 6


def _depth(value: Any) -> int:
    """Nesting depth, iteratively (a hostile body must not recurse the validator)."""
    deepest, stack = 0, [(value, 1)]
    while stack:
        v, d = stack.pop()
        if isinstance(v, (dict, list)):
            deepest = max(deepest, d)
            if deepest > MAX_DEPTH:
                return deepest
            stack.extend((x, d + 1) for x in (v.values() if isinstance(v, dict) else v))
    return deepest


def _no_constant(name: str):
    raise ValueError(f"{name} is not JSON")  # NaN, Infinity and -Infinity are Python extensions, not JSON


def parse_body(event: dict, endpoint: str) -> dict:
    """The request body as a bounded JSON object, or a 4xx ``ApiError``. Only client-input failures are
    mapped here (bad base64, bad UTF-8, invalid or over-deep JSON); application errors still surface as 500."""
    raw = event.get("body") or ""
    if len(raw) > MAX_BODY * 4 // 3 + 4:
        raise ApiError(413, "too_large", "Request too large.")
    if event.get("isBase64Encoded"):
        try:
            raw = base64.b64decode(raw, validate=True).decode("utf-8")
        except ValueError as e:  # binascii.Error and UnicodeDecodeError are ValueErrors
            raise ApiError(400, "invalid_body", "The request body is not valid base64 text.") from e
    if len(raw) > MAX_BODY:
        raise ApiError(413, "too_large", "Request too large.")
    if not raw:
        return {}
    hook = None
    if endpoint == "allocation":
        from .allocation_api import strict_object as hook
    try:
        body = json.loads(raw, object_pairs_hook=hook, parse_constant=_no_constant)
    except ApiError:
        raise
    except (ValueError, RecursionError) as e:
        raise ApiError(400, "invalid_json", "Send a valid bounded JSON object.") from e
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_json", "Send a JSON object.")
    if _depth(body) > MAX_DEPTH:
        raise ApiError(400, "invalid_json", "Send a valid bounded JSON object.")
    return body


def handler(event, context):
    now = time.time()
    http = (event.get("requestContext") or {}).get("http") or {}
    method, path = http.get("method", "GET"), event.get("rawPath", "/")
    request_id = (event.get("requestContext") or {}).get("requestId") or getattr(context, "aws_request_id", None)
    endpoint = next((name for m, pattern, name in _ROUTES if m == method and re.fullmatch(pattern, path)), "unknown")
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    if method == "OPTIONS":  # CORS preflight; API Gateway adds the Access-Control headers
        return {"statusCode": 204, "headers": {"cache-control": "no-store"}, "body": ""}
    status, payload = 500, {"error": {"code": "internal", "message": "Something went wrong. Try again."}}
    retry_after = None
    try:
        body = parse_body(event, endpoint)
        status, payload = route(method, path, headers, body, now, event.get("queryStringParameters"), http.get("sourceIp"))
    except json.JSONDecodeError:
        status, payload = 400, {"error": {"code": "invalid_json", "message": "Send a JSON object."}}
    except ApiError as e:
        status, payload = e.status, {"error": {"code": e.code, "message": e.message}}
        retry_after = e.retry_after
    except Conflict as e:
        status, payload = 409, {"error": {"code": e.code, "message": str(e), **({"detail": e.detail} if e.detail else {})}}
    except Busy as e:  # expected contention or throttling, not an application failure
        status, payload = 503, {"error": {"code": "busy", "message": str(e)}}
        log.warning(json.dumps({"route": endpoint, "event": "busy", "request_id": request_id}))
    except NotFound:
        status, payload = 404, {"error": {"code": "not_found", "message": "No such referral in this session."}}
    except Exception as e:  # noqa: BLE001
        from botocore.exceptions import ClientError

        if isinstance(e, ClientError) and e.response.get("Error", {}).get("Code") in (
                "ThrottlingException", "ProvisionedThroughputExceededException", "RequestLimitExceeded"):
            status, payload = 503, {"error": {"code": "busy", "message": "The service is busy. Retry."}}
            log.warning(json.dumps({"event": "throttled", "error": e.response["Error"]["Code"], "request_id": request_id}))
        else:
            log.error(json.dumps({"route": endpoint, "method": method, "request_id": request_id,
                                  "error": type(e).__name__}))
    response_headers = {"content-type": "application/json", "cache-control": "no-store"}
    if endpoint == "allocation":
        response_headers["cache-control"] = "private, no-store"
    if retry_after:
        response_headers["retry-after"] = str(retry_after)
    if request_id:
        response_headers["x-request-id"] = request_id
        if status >= 400:
            payload["error"]["request_id"] = request_id
    body = json.dumps(payload, default=str)
    if status == 200 and endpoint in ("city", "shelter", "insights"):
        tag = '"' + hashlib.sha256(body.encode()).hexdigest() + '"'
        response_headers.update({"etag": tag, "cache-control": "public, max-age=60, must-revalidate"})
        if tag in [x.strip() for x in headers.get("if-none-match", "").split(",")]:
            status, body = 304, ""
    log.info(json.dumps({"route": endpoint, "method": method, "status": status, "request_id": request_id,
                         "error": payload.get("error", {}).get("code"), "ms": int((time.time() - now) * 1000)}))
    return {"statusCode": status, "headers": response_headers, "body": body}


def expiry_handler(event, context):
    """EventBridge Scheduler target: a one-time expiry event, or the 5-minute reconciler ({"reconcile": true})."""
    st = store()
    if (event or {}).get("reconcile"):
        out = st.reconcile()
        log.info(json.dumps({"event": "reconcile", **out}))
        return out
    seq = event.get("attempt_seq")
    r = st.expire_due(str(event.get("ws", "")), str(event.get("rid", "")),
                      attempt_seq=seq if _int(seq) else None,
                      deadline=event["at"] if _int(event.get("at")) else None)
    return {"state": r["state"] if r else None}
