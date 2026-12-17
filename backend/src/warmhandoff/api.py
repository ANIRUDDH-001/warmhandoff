"""HTTP API (API Gateway HTTP API, payload v2) for WarmHandoff.

Public, read-only:   GET /health, GET /city, GET /shelters/{code}
Sessions:            POST /sessions (volunteer), POST /sessions/caretaker
Volunteer:           POST /options, POST /referrals, GET /referrals, GET /referrals/{id},
                     POST /referrals/{id}/cancel | /fallback | /extend
Caretaker (simulated in the demo):
                     GET /caretaker/referrals, PUT /caretaker/places/{code},
                     POST /caretaker/referrals/{id}/confirm | /decline | /arrived | /extend

Errors are JSON: {"error": {"code": ..., "message": ...}}. Logs never contain
intake details, notes, tokens or pickup points.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

from . import auth
from .domain.ranking import Decision, NightCount, ShelterFacts, StraightLineRouter, decide
from .domain.suitability import Category, Person
from .referrals import Conflict, NotFound, Replay, Store

log = logging.getLogger()
log.setLevel(logging.INFO)

DELHI = (28.35, 28.95, 76.80, 77.40)
MAX_PEOPLE = 8
NEEDS = ("wheelchair", "deaddiction", "unwell")
TRI = ("yes", "no", "unknown")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ---------- AWS clients and caches (per container) ----------

_clients: dict[str, Any] = {}


def client(name: str):
    if name not in _clients:
        import boto3
        from botocore.config import Config

        cfg = Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 2, "mode": "standard"})
        _clients[name] = boto3.client(name, config=cfg)
    return _clients[name]


_snap: dict[str, Any] = {"checked": 0.0, "id": None, "data": None}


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


def schedule_expiry(ws: str, rid: str, at: int) -> None:
    """One-time backstop schedule; deletes itself after it runs (minute precision)."""
    if not os.environ.get("EXPIRY_ARN"):
        return
    fire = datetime.fromtimestamp((at // 60 + 1) * 60, timezone.utc)
    client("scheduler").create_schedule(
        Name=f"wh-{rid}-{at}"[:64],
        GroupName=os.environ.get("SCHEDULE_GROUP", "default"),
        ScheduleExpression=f"at({fire.strftime('%Y-%m-%dT%H:%M:%S')})",
        ScheduleExpressionTimezone="UTC",
        FlexibleTimeWindow={"Mode": "OFF"},
        ActionAfterCompletion="DELETE",
        Target={"Arn": os.environ["EXPIRY_ARN"], "RoleArn": os.environ["SCHEDULER_ROLE_ARN"],
                "Input": json.dumps({"ws": ws, "rid": rid}), "RetryPolicy": {"MaximumRetryAttempts": 2}},
    )


class LocationRouter:
    """Amazon Location road times for the shortlist only (≤ 8 destinations)."""

    def legs(self, origin, dests):
        from .domain.ranking import Leg

        r = client("geo-routes").calculate_route_matrix(
            Origins=[{"Position": [origin[1], origin[0]]}],
            Destinations=[{"Position": [d[1], d[0]]} for d in dests],
            RoutingBoundary={"Unbounded": True}, TravelMode="Car",
        )
        out = []
        for cell in r["RouteMatrix"][0]:
            if "Error" in cell or "Duration" not in cell:
                out.append(None)
            else:
                out.append(Leg(float(cell["Distance"]), float(cell["Duration"]), "road"))
        return out


def router():
    return LocationRouter() if os.environ.get("ROUTING", "location") == "location" else StraightLineRouter()


# ---------- snapshot views ----------


def _facts(s: dict) -> ShelterFacts:
    return ShelterFacts(
        s["code"], s["name"], s["type"], s["capacity"], s["lat"], s["lng"],
        tuple(NightCount(datetime.fromisoformat(n["night"]).date(), n["count"],
                         datetime.fromisoformat(n["reported_at"]) if n["reported_at"] else None)
              for n in s["nights"]),
    )


def _meta(snap: dict) -> dict:
    return {"snapshot_id": snap["snapshot_id"], "page_generated_at": snap["page_generated_at"],
            "fetched_at": snap["fetched_at"], "last_night": snap["last_night"], "source": snap["source"]}


def _last(s: dict) -> dict:
    known = [n for n in s["nights"] if n["count"] is not None and n["reported_at"]]
    if not known:
        return {"count": None, "night": None, "reported_at": None}
    n = known[-1]
    return {"count": n["count"], "night": n["night"], "reported_at": n["reported_at"]}


def city(now: float) -> dict:
    snap = current_snapshot(now)
    return {
        **_meta(snap), "summary": snap["summary"], "ingest": ingest_status(),
        "shelters": [{
            "code": s["code"], "name": s["name"], "type": s["type"], "capacity": s["capacity"],
            "lat": s["lat"], "lng": s["lng"], "labels": s["labels"], "last": _last(s),
            "last_night_count": next((n["count"] for n in s["nights"] if n["night"] == snap["last_night"]), None),
        } for s in snap["shelters"]],
    }


def shelter(code: str, now: float) -> dict:
    snap = current_snapshot(now)
    s = next((x for x in snap["shelters"] if x["code"] == code), None)
    if not s:
        raise ApiError(404, "not_found", "No shelter with that code.")
    return {**_meta(snap), "shelter": {k: v for k, v in s.items() if k != "nsid"}, "last": _last(s)}


# ---------- intake ----------


def parse_intake(body: dict) -> dict:
    people = body.get("people")
    if not isinstance(people, list) or not 1 <= len(people) <= MAX_PEOPLE:
        raise ApiError(400, "invalid_people", f"Add between 1 and {MAX_PEOPLE} people.")
    cats = {c.value for c in Category}
    clean_people = []
    for p in people:
        if not isinstance(p, dict) or p.get("category") not in cats:
            raise ApiError(400, "invalid_person", "Each person needs a category (or 'not disclosed').")
        needs = p.get("needs") or {}
        cp = {"category": p["category"]}
        for n in NEEDS:
            v = needs.get(n, "unknown")
            if v not in TRI:
                raise ApiError(400, "invalid_need", f"{n} must be yes, no or unknown.")
            cp[n] = v
        clean_people.append(cp)
    pick = body.get("pickup") or {}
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
    d = decide([_facts(s) for s in snap["shelters"]], group_of(intake), pickup,
               datetime.fromtimestamp(now, timezone.utc), router=router())
    out = decision_json(d)
    approx = {s["code"] for s in snap["shelters"] if s.get("coord_source") == "geocoded"}
    for o in out["options"]:
        o["approx_location"] = o["code"] in approx
    unknown_needs = sorted({n for p in intake["people"] for n in NEEDS if p[n] == "unknown"})
    if "wheelchair" in unknown_needs:
        out["notes"].append("Ask whether anyone needs step-free access before you call.")
    saved = store().save_decision(ws, intake, [referral_option(o) for o in out["options"]], out["outcome"], now)
    return {**_meta(snap), "intake": intake, "decision_id": saved["id"], "decision_expires_at": saved["expires_at"], **out}


def referral_option(o: dict) -> dict:
    """What a referral keeps about an option: server facts only, copied from the decision."""
    unknown = [c["reason"] for c in o["suitability"]["checks"] if c["verdict"] == "unknown"]
    return {"code": o["code"], "name": o["name"], "lat": o["lat"], "lng": o["lng"],
            "eta_s": o["travel"]["seconds"], "travel_source": o["travel"]["source"],
            "evidence_tier": o["evidence"]["tier"], "suitability": o["suitability"]["verdict"],
            "needs_confirmation": o["suitability"]["verdict"] == "unknown", "to_confirm": unknown,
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
            "evidence": ev(o.evidence),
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


def create_referral(ws: str, body: dict, now: float, idem_key: str) -> dict:
    """Create a referral from a recommendation this session received (never from client-sent options)."""
    did = body.get("decision_id")
    if not isinstance(did, str) or not re.fullmatch(r"dec_[\w-]{6,20}", did):
        raise ApiError(400, "invalid_decision", "Send the decision_id from your search.")
    choice = body.get("choice", 0)
    if not isinstance(choice, int) or isinstance(choice, bool):
        raise ApiError(400, "invalid_choice", "choice must be an option index.")
    st = store()
    d = st.load_decision(ws, did, now)
    if not d["options"]:
        raise ApiError(409, "no_options", "This search found no shelter to request.")
    confirmed = body.get("confirmed_suitability") is True
    return ref_view(st.create(ws, d["intake"], d["options"], choice, now, idem_key=idem_key,
                              confirmed=confirmed, decision_id=did), now)


# ---------- routing ----------

_ROUTES = [
    ("GET", r"/health", "health"),
    ("GET", r"/city", "city"),
    ("GET", r"/shelters/(?P<code>[0-9A-Za-z]{1,6})", "shelter"),
    ("POST", r"/sessions", "session"),
    ("POST", r"/sessions/caretaker", "caretaker_session"),
    ("POST", r"/options", "options"),
    ("POST", r"/referrals", "create"),
    ("GET", r"/referrals", "list"),
    ("GET", r"/referrals/(?P<rid>ref_[\w-]{6,20})", "get"),
    ("POST", r"/referrals/(?P<rid>ref_[\w-]{6,20})/(?P<act>cancel|fallback|extend)", "vol_action"),
    ("GET", r"/caretaker/referrals", "ct_list"),
    ("PUT", r"/caretaker/places/(?P<code>[0-9A-Za-z]{1,6})", "ct_places"),
    ("POST", r"/caretaker/referrals/(?P<rid>ref_[\w-]{6,20})/(?P<act>confirm|decline|arrived|extend)", "ct_action"),
]


def route(method: str, path: str, headers: dict, body: dict, now: float) -> tuple[int, dict]:
    for m, pattern, name in _ROUTES:
        match = re.fullmatch(pattern, path)
        if match and m == method:
            return dispatch(name, match.groupdict(), headers, body, now)
    raise ApiError(404, "not_found", "No such endpoint.")


def _session(headers: dict, role: str) -> auth.Session:
    h = headers.get("authorization", "")
    token = h[7:] if h.lower().startswith("bearer ") else None
    try:
        return auth.verify(token, role)
    except auth.AuthError as e:
        raise ApiError(401, "unauthorised", str(e)) from e


def dispatch(name: str, p: dict, headers: dict, body: dict, now: float) -> tuple[int, dict]:
    if name == "health":
        return 200, {"ok": True, "time": int(now)}
    if name == "city":
        return 200, city(now)
    if name == "shelter":
        return 200, shelter(p["code"], now)
    if name == "session":
        ws = auth.new_workspace()
        return 201, {"token": auth.issue(ws, "volunteer"), "workspace": ws, "role": "volunteer"}
    if name == "caretaker_session":
        s = _session(headers, "volunteer")
        return 201, {"token": auth.issue(s.workspace, "caretaker"), "workspace": s.workspace, "role": "caretaker",
                     "simulated": True}
    if name == "options":
        return 200, options(_session(headers, "volunteer").workspace, body, now)

    st = store()
    if name in ("create", "list", "get", "vol_action"):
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
            return 200, {"referrals": [ref_view(r, now) for r in st.list(ws, now)], "server_time": int(now)}
        if name == "get":
            return 200, ref_view(st.get(ws, p["rid"], now), now)
        if p["act"] == "fallback":
            r = st.fallback(ws, p["rid"], now=now, confirmed=body.get("confirmed_suitability") is True)
        else:
            r = {"cancel": st.cancel, "extend": st.request_extension}[p["act"]](ws, p["rid"], now=now)
        return 200, ref_view(r, now)

    ws = _session(headers, "caretaker").workspace
    if name == "ct_list":
        refs = [ref_view(r, now) for r in st.list(ws, now)]
        return 200, {"referrals": refs, "pools": st.pools(ws), "simulated": True, "server_time": int(now)}
    if name == "ct_places":
        free = body.get("free")
        if not isinstance(free, int):
            raise ApiError(400, "invalid_places", "free must be a whole number.")
        ver = body.get("version")
        if ver is not None and (not isinstance(ver, int) or isinstance(ver, bool)):
            raise ApiError(400, "invalid_version", "version must be the pool version you were shown.")
        return 200, {"pool": st.set_places(ws, p["code"], free, expected_version=ver, now=now), "simulated": True}
    rid, act = p["rid"], p["act"]
    if act == "confirm":
        minutes = body.get("hold_minutes", 30)
        if not isinstance(minutes, int):
            raise ApiError(400, "invalid_minutes", "hold_minutes must be a whole number.")
        r = st.confirm(ws, rid, minutes, now)
    elif act == "decline":
        r = st.decline(ws, rid, str(body.get("reason") or "No reason given"), now)
    elif act == "arrived":
        r = st.arrived(ws, rid, now)
    else:
        r = st.grant_extension(ws, rid, now)
    return 200, ref_view(r, now)


def handler(event, context):
    now = time.time()
    http = (event.get("requestContext") or {}).get("http") or {}
    method, path = http.get("method", "GET"), event.get("rawPath", "/")
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    if method == "OPTIONS":  # CORS preflight; API Gateway adds the Access-Control headers
        return {"statusCode": 204, "headers": {"cache-control": "no-store"}, "body": ""}
    status, payload = 500, {"error": {"code": "internal", "message": "Something went wrong. Try again."}}
    try:
        raw = event.get("body") or ""
        if event.get("isBase64Encoded"):
            import base64

            raw = base64.b64decode(raw).decode()
        if len(raw) > 20_000:
            raise ApiError(413, "too_large", "Request too large.")
        body = json.loads(raw) if raw else {}
        if not isinstance(body, dict):
            raise ApiError(400, "invalid_json", "Send a JSON object.")
        status, payload = route(method, path, headers, body, now)
    except json.JSONDecodeError:
        status, payload = 400, {"error": {"code": "invalid_json", "message": "Send a JSON object."}}
    except ApiError as e:
        status, payload = e.status, {"error": {"code": e.code, "message": e.message}}
    except Conflict as e:
        status, payload = 409, {"error": {"code": e.code, "message": str(e)}}
    except NotFound:
        status, payload = 404, {"error": {"code": "not_found", "message": "No such referral in this session."}}
    except Exception as e:  # noqa: BLE001
        log.error(json.dumps({"route": path, "method": method, "error": type(e).__name__}))
    log.info(json.dumps({"route": re.sub(r"ref_[\w-]+", "ref_*", path), "method": method, "status": status,
                         "ms": int((time.time() - now) * 1000)}))
    return {"statusCode": status, "headers": {"content-type": "application/json", "cache-control": "no-store"},
            "body": json.dumps(payload, default=str)}


def expiry_handler(event, context):
    """EventBridge Scheduler backstop target."""
    st = store()
    r = st.expire_due(str(event.get("ws", "")), str(event.get("rid", "")))
    return {"state": r["state"] if r else None}
