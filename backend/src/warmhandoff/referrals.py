"""Referral state machine on DynamoDB (single table, workspace-keyed).

States and allowed transitions (``TRANSITIONS``; checked in code *and* in every condition expression)
  REQUESTED  waiting for the caretaker's answer until ``expires_at``  -> HELD | DECLINED | EXPIRED | CANCELLED
  HELD       places held until ``expires_at``                         -> HELD (extension) | ARRIVED | EXPIRED | CANCELLED
  DECLINED / EXPIRED / CANCELLED                                       -> REQUESTED (fallback to the next option)
  ARRIVED    terminal
A fallback starts a new *attempt*: ``attempt_seq`` goes up by one and every attempt-specific field
(hold time, extension, confirmation) is replaced or removed, so nothing carries over to another shelter.

Guarantees (docs/CODEX_HANDOVER.md, "Referral state machine")
* Every transition is one DynamoDB transaction: a version- and state-conditioned update of the
  referral, an append-only audit event, and (for holds, releases, arrivals) the place pool.
* Server time is authoritative. Every action is conditioned on ``expires_at > now``; every read expires
  overdue referrals first ("lazy expiry"). One-time schedules and the DUE-marker reconciler only make
  sure referrals nobody looks at still release their places; neither is needed for correctness.
* Places can never be over-held or go negative: holds need ``available >= n``; releases ``held >= n``;
  arrivals ``held >= n AND free >= n``. Pool edits need the version the caretaker started from.
* Idempotency keys are bound to a hash of the canonical request and are looked up before anything
  that changes with time, so a lost response can be retried after the recommendation expires.
* One recommendation can start at most one referral (DECREF lock item).
* Keys start with the workspace taken from the verified session.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any, Callable

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

log = logging.getLogger(__name__)

REPLY_SECONDS = int(os.environ.get("REPLY_SECONDS", "180"))
HOLD_MINUTES = int(os.environ.get("HOLD_MINUTES", "30"))
EXTENSION_MINUTES = 15
DECISION_SECONDS = 15 * 60  # a recommendation can start a referral for 15 minutes
FALLBACK_SECONDS = 60 * 60  # a referral may move to its next stored option for 60 minutes (D-48)
IDEM_RETAIN_SECONDS = 24 * 3600  # a retry with the same key returns the original result for 24 h (D-46)
KEEP_SECONDS = 3 * 24 * 3600  # TTL clean-up of demo data (never used for correctness)
MAX_PLACES = 500  # bound for shelters whose listed capacity is 0 or unknown (D-47)
OPEN = ("REQUESTED", "HELD")
RETRYABLE = ("DECLINED", "EXPIRED", "CANCELLED")
TRANSITIONS = {
    "REQUESTED": {"HELD", "DECLINED", "EXPIRED", "CANCELLED"},
    "HELD": {"HELD", "ARRIVED", "EXPIRED", "CANCELLED"},
    "DECLINED": {"REQUESTED"},
    "EXPIRED": {"REQUESTED"},
    "CANCELLED": {"REQUESTED"},
    "ARRIVED": set(),
}
DECLINE_REASONS = {
    "full": "Full tonight",
    "cannot_take_group": "Can't take this group",
    "needs_not_met": "Can't meet this group's needs",
    "closed": "Closed tonight",
}
SWEEP_LIMIT = 200  # page size for legacy workspace queries
MAX_SWEEP_PAGES = 10  # fail closed under extreme history instead of silently missing holds
DUE_BATCH = 100  # markers handled per reconciler run

_ser, _de = TypeSerializer(), TypeDeserializer()


def _dump(d: dict) -> dict:
    return {k: _ser.serialize(v) for k, v in d.items() if v is not None}


def _load(item: dict) -> dict:
    return _plain({k: _de.deserialize(v) for k, v in item.items()})


def _plain(v: Any) -> Any:
    """Decimals from DynamoDB back to int/float for JSON."""
    from decimal import Decimal

    if isinstance(v, Decimal):
        return int(v) if v == int(v) else float(v)
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def _num(v: Any) -> Any:
    """Floats to Decimal for DynamoDB."""
    from decimal import Decimal

    if isinstance(v, float):
        return Decimal(str(v))
    if isinstance(v, dict):
        return {k: _num(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_num(x) for x in v]
    return v


class Conflict(Exception):
    """The action is not allowed in the current state (HTTP 409)."""

    def __init__(self, message: str, failed: tuple[int, ...] = (), code: str = "conflict",
                 detail: dict | None = None):
        super().__init__(message)
        self.failed = failed  # indexes of transaction items whose condition failed
        self.code = code
        self.detail = detail


class Busy(Exception):
    """A concurrent request holds the same record or the store is throttling: retry shortly (HTTP 503)."""


class Replay(Exception):
    """The idempotency key was already used for the same request; ``rid`` is the referral it created."""

    def __init__(self, rid: str):
        super().__init__(rid)
        self.rid = rid


class NotFound(Exception):
    pass


# ---------- confirmation policy (P0-E) ----------


@dataclass(frozen=True)
class Confirmation:
    """What the volunteer says they confirmed, for one named shelter.

    In this deployment no real shelter is contacted: the stored record is marked ``simulated`` and the UI says so.
    """

    code: str | None = None
    suitability: bool = False
    capacity: bool = False


def needs_capacity_confirmation(option: dict) -> bool:
    """Capacity evidence is enough only when last night's report showed room for the whole group (evidence
    group 0). Options stored before P0 have no evidence group and are treated as insufficient."""
    return option.get("evidence_group") != 0


def required_confirmations(option: dict) -> list[str]:
    out = []
    if option.get("suitability") == "unknown" or option.get("needs_confirmation"):
        out.append("suitability")
    if needs_capacity_confirmation(option):
        out.append("capacity")
    return out


def check_confirmation(option: dict, conf: Confirmation | None, attempt_seq: int, now: float) -> dict | None:
    """Server-side gate used by create, fallback and hold. Returns the confirmation record to store.

    * An explicitly incompatible shelter can never be requested, whatever is confirmed.
    * Unknown suitability needs ``suitability``; insufficient capacity evidence needs ``capacity``.
    * A confirmation names the shelter it is for and never applies to another one.
    """
    if option.get("suitability") == "no":
        raise Conflict("This shelter's label rules out this group. It can't be requested.", code="incompatible")
    need = required_confirmations(option)
    if not need:
        return None
    conf = conf or Confirmation()
    if conf.code is not None and conf.code != option["code"]:
        raise Conflict("That confirmation is for a different shelter.", code="confirmation_mismatch")
    if "suitability" in need and not conf.suitability:
        raise Conflict("Confirm with the shelter that it takes everyone in the group first.",
                       code="confirm_suitability", detail={"required": need})
    if "capacity" in need and not conf.capacity:
        raise Conflict("Last night's report doesn't show room for this group. Confirm space with the shelter first.",
                       code="confirm_capacity", detail={"required": need})
    if conf.code is None:
        raise Conflict("Say which shelter you confirmed.", code="confirmation_mismatch")
    return {"code": option["code"], "attempt_seq": attempt_seq, "suitability": "suitability" in need,
            "to_confirm": list(option.get("to_confirm") or []), "capacity": "capacity" in need,
            "by": "volunteer", "at": int(now), "simulated": True}


def request_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass
class Store:
    client: Any
    table: str
    schedule: Callable[[str, str, int, int], None] | None = None  # (workspace, rid, at_epoch, attempt_seq)
    sleep: Callable[[float], None] = time.sleep

    # ---------- reads ----------

    def get(self, ws: str, rid: str, now: float | None = None, with_events: bool = True) -> dict:
        now = time.time() if now is None else now
        item = self._get_raw(ws, rid)
        if item["state"] in OPEN and item["expires_at"] <= now:
            self._expire(item, now)
            item = self._get_raw(ws, rid)
        if with_events:
            item["events"] = self.events(ws, rid)
        return item

    def list(self, ws: str, now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        out = []
        for item in self._refs(ws):
            if item["state"] in OPEN and item["expires_at"] <= now:
                self._expire(item, now)
                item = self._get_raw(ws, item["id"])
            out.append(item)
        return sorted(out, key=lambda r: r["created_at"], reverse=True)

    def list_page(self, ws: str, limit: int, after: str | None, now: float) -> tuple[list[dict], str | None]:
        pk = f"WS#{ws}"
        start = {"ExclusiveStartKey": _dump({"pk": pk, "sk": after})} if after else {}
        resp = self.client.query(TableName=self.table, KeyConditionExpression="pk = :pk AND begins_with(sk, :p)",
                                 ExpressionAttributeValues=_dump({":pk": pk, ":p": "REF#"}),
                                 Limit=limit, ConsistentRead=True, **start)
        out = []
        for raw in resp.get("Items", []):
            item = _load(raw)
            if item["state"] in OPEN and item["expires_at"] <= now:
                self._expire(item, now)
                try:
                    item = self._get_raw(ws, item["id"])
                except NotFound:
                    continue
            out.append(item)
        return out, resp.get("LastEvaluatedKey", {}).get("sk", {}).get("S")

    def events_page(self, ws: str, rid: str, limit: int, after: str | None) -> tuple[list[dict], str | None]:
        self._get_raw(ws, rid)
        pk = f"WS#{ws}#REF#{rid}"
        start = {"ExclusiveStartKey": _dump({"pk": pk, "sk": after})} if after else {}
        resp = self.client.query(TableName=self.table, KeyConditionExpression="pk = :pk",
                                 ExpressionAttributeValues=_dump({":pk": pk}), Limit=limit, ConsistentRead=True, **start)
        return [_strip(_load(i)) for i in resp.get("Items", [])], resp.get("LastEvaluatedKey", {}).get("sk", {}).get("S")

    def events(self, ws: str, rid: str) -> list[dict]:
        resp = self.client.query(
            TableName=self.table, KeyConditionExpression="pk = :pk",
            ExpressionAttributeValues=_dump({":pk": f"WS#{ws}#REF#{rid}"}), ConsistentRead=True)
        return [_strip(_load(i)) for i in resp.get("Items", [])]

    def pool(self, ws: str, code: str) -> dict | None:
        r = self.client.get_item(TableName=self.table, Key=_dump({"pk": f"WS#{ws}", "sk": f"POOL#{code}"}),
                                 ConsistentRead=True)
        return _strip(_load(r["Item"])) if "Item" in r else None

    def pools(self, ws: str, now: float | None = None) -> list[dict]:
        resp = self.client.query(
            TableName=self.table, KeyConditionExpression="pk = :pk AND begins_with(sk, :p)",
            ExpressionAttributeValues=_dump({":pk": f"WS#{ws}", ":p": "POOL#"}), ConsistentRead=True)
        pools = [_load(i) for i in resp.get("Items", [])]
        for pool in pools:
            self.sweep(ws, pool["code"], now)
        return [p for pool in pools if (p := self.pool(ws, pool["code"])) is not None]

    def sweep(self, ws: str, code: str | None = None, now: float | None = None) -> int:
        """Expire overdue open referrals in a workspace (optionally for one shelter) so they stop blocking places."""
        now = time.time() if now is None else now
        if code is not None:
            pool = self.pool(ws, code)
            if pool is None or not pool["held"]:
                return 0
            holds = self._hold_markers(ws, code)
            verified = self.pool(ws, code)
            if verified and verified["version"] == pool["version"] and sum(h["places"] for h in holds) == pool["held"]:
                return sum(self._sweep_hold(ws, h, now) for h in holds if h["deadline"] <= now)
            # Pre-index holds and concurrent changes can cause a mismatch. Use the bounded legacy query.
        n = 0
        for item in self._refs(ws):
            if item["state"] in OPEN and item["expires_at"] <= now and (code is None or item["current"]["code"] == code):
                self._expire(item, now)
                updated = self._get_raw(ws, item["id"])
                if updated["state"] in OPEN and updated["expires_at"] <= now:
                    raise Busy("An overdue referral is still being released. Retry shortly.")
                n += int(updated["state"] == "EXPIRED")
        return n

    def _hold_markers(self, ws: str, code: str) -> list[dict]:
        params = dict(TableName=self.table, KeyConditionExpression="pk = :pk AND begins_with(sk, :p)",
                      ExpressionAttributeValues=_dump({":pk": f"WS#{ws}", ":p": f"HOLD#{code}#"}),
                      Limit=SWEEP_LIMIT, ConsistentRead=True)
        holds = []
        for _ in range(MAX_SWEEP_PAGES):
            resp = self.client.query(**params)
            holds.extend(_load(i) for i in resp.get("Items", []))
            if not resp.get("LastEvaluatedKey"):
                return holds
            params["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        raise Busy("Too many active holds to check safely. Retry shortly.")

    def _sweep_hold(self, ws: str, marker: dict, now: float) -> int:
        result = self.expire_due(ws, marker["rid"], now, marker["attempt_seq"], marker["deadline"])
        if result and result["state"] == "HELD" and result["expires_at"] <= now:
            raise Busy("An overdue hold is still being released. Retry shortly.")
        return int(bool(result and result["state"] == "EXPIRED"))

    # ---------- recommendations (server-authoritative, immutable receipts) ----------

    def save_decision(self, ws: str, intake: dict, options: list[dict], outcome: str, now: float | None = None,
                      receipt: dict | None = None) -> dict:
        now = time.time() if now is None else now
        did = "dec_" + secrets.token_urlsafe(9)
        item = {"pk": f"WS#{ws}", "sk": f"DEC#{did}", "id": did, "intake": intake, "options": options,
                "outcome": outcome, "receipt": receipt or {}, "created_at": int(now),
                "expires_at": int(now) + DECISION_SECONDS, "ttl": int(now) + KEEP_SECONDS}
        self.client.put_item(TableName=self.table, Item=_dump(_num(item)), ConditionExpression="attribute_not_exists(pk)")
        return {"id": did, "expires_at": item["expires_at"]}

    def load_decision(self, ws: str, did: str, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        r = self.client.get_item(TableName=self.table, Key=_dump({"pk": f"WS#{ws}", "sk": f"DEC#{did}"}),
                                 ConsistentRead=True)
        if "Item" not in r:
            raise Conflict("That recommendation is not in this session. Search again.", code="decision_unknown")
        d = _load(r["Item"])
        if d["expires_at"] <= now:
            raise Conflict("That recommendation is more than 15 minutes old. Search again.", code="decision_expired")
        return d

    # ---------- idempotency (P0-B) ----------

    def idem_lookup(self, ws: str, key: str, req_hash: str) -> None:
        """Raise Replay for the same request, Conflict for a different request under the same key; else return.

        Honoured for as long as the record exists (at least IDEM_RETAIN_SECONDS); TTL deletion only happens later."""
        rec = self._idem(ws, key)
        if rec is None:
            return
        if rec.get("hash") != req_hash:
            raise Conflict("This Idempotency-Key was already used for a different request.", code="idempotency_conflict")
        raise Replay(rec["rid"])

    def _idem(self, ws: str, key: str) -> dict | None:
        r = self.client.get_item(TableName=self.table, Key=_dump({"pk": f"WS#{ws}", "sk": f"IDEM#{key}"}),
                                 ConsistentRead=True)
        if "Item" not in r:
            return None
        rec = _load(r["Item"])
        if "rid" not in rec and "response" in rec:  # pre-P0 records have no hash, so they never replay blindly
            rec["rid"] = json.loads(rec["response"])["id"]
        return rec

    # ---------- volunteer actions ----------

    def create(self, ws: str, intake: dict, options: list[dict], choice: int, now: float | None = None,
               idem_key: str | None = None, req_hash: str | None = None, confirm: Confirmation | None = None,
               decision_id: str | None = None, receipt: dict | None = None,
               decision_created_at: int | None = None) -> dict:
        """Create a referral. The referral, its first event, its DUE marker, the one-referral-per-decision
        lock and the idempotency record commit in one transaction."""
        now = time.time() if now is None else now
        if idem_key:
            self.idem_lookup(ws, idem_key, req_hash or "")
        if not 0 <= choice < len(options):
            raise Conflict("No such option.", code="invalid_choice")
        option = options[choice]
        conf = check_confirmation(option, confirm, 1, now)
        rid = "ref_" + secrets.token_urlsafe(9)
        expires = int(now) + REPLY_SECONDS
        item = {
            "pk": f"WS#{ws}", "sk": f"REF#{rid}", "id": rid, "workspace": ws,
            "state": "REQUESTED", "version": 1, "attempt": choice, "attempt_seq": 1, "tried": [option["code"]],
            "created_at": int(now), "updated_at": int(now), "expires_at": expires,
            "intake": intake, "options": options, "current": {**option, "confirmation": conf},
            "places": intake["group_size"], "ttl": int(now) + KEEP_SECONDS,
            "decision_id": decision_id, "decision_created_at": decision_created_at or int(now), "receipt": receipt,
        }
        ops = [
            {"Put": {"TableName": self.table, "Item": _dump(_num(item)), "ConditionExpression": "attribute_not_exists(pk)"}},
            self._event(ws, rid, now, "requested", "volunteer",
                        {"shelter": option["code"], "attempt_seq": 1, "reply_by": expires, "confirmation": conf}),
            self._due(ws, rid, expires, 1),
        ]
        lock_at = idem_at = None
        if decision_id:
            lock_at = len(ops)
            ops.append({"Put": {"TableName": self.table, "ConditionExpression": "attribute_not_exists(pk)",
                                "Item": _dump({"pk": f"WS#{ws}", "sk": f"DECREF#{decision_id}", "rid": rid,
                                               "ttl": int(now) + KEEP_SECONDS})}})
        if idem_key:
            idem_at = len(ops)
            ops.append({"Put": {"TableName": self.table, "ConditionExpression": "attribute_not_exists(pk)",
                                "Item": _dump({"pk": f"WS#{ws}", "sk": f"IDEM#{idem_key}", "rid": rid,
                                               "hash": req_hash or "", "created_at": int(now),
                                               "retain_until": int(now) + IDEM_RETAIN_SECONDS,
                                               "ttl": int(now) + IDEM_RETAIN_SECONDS + 24 * 3600})}})
        try:
            self._tx(ops)
        except (Conflict, Busy) as e:
            failed = e.failed if isinstance(e, Conflict) else ()
            if idem_key:
                # A concurrent request with the same key may have committed (DynamoDB does not always say which
                # item failed) or may still be committing: the key record decides, before anything else.
                self.idem_lookup(ws, idem_key, req_hash or "")  # raises Replay / Conflict once visible
                if isinstance(e, Busy) or idem_at in failed:
                    for delay in (0.05, 0.1, 0.2, 0.4):
                        self.sleep(delay)
                        self.idem_lookup(ws, idem_key, req_hash or "")
                    raise Busy("A request with this key is still being processed. Retry.") from e
            if lock_at is not None and lock_at in failed:
                raise Conflict("This recommendation already started a referral. Open it from My referrals.",
                               code="decision_used") from e
            raise
        self._schedule(ws, rid, expires, 1)
        return self.get(ws, rid, now)

    def cancel(self, ws: str, rid: str, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] not in OPEN:
            raise Conflict(f"Can't cancel a {item['state'].lower()} referral.", code="invalid_state")
        ops = [self._transition(item, "CANCELLED", now, open_required=True)]
        if item["state"] == "HELD":
            ops.append(self._release(item))
            ops.append(self._remove_hold(item))
        ops.append(self._event(ws, rid, now, "cancelled", "volunteer", {"attempt_seq": _seq(item)}))
        self._tx(ops)
        return self.get(ws, rid, now)

    def fallback(self, ws: str, rid: str, now: float | None = None, confirm: Confirmation | None = None,
                 still_valid: Callable[[dict, dict], str | None] | None = None) -> dict:
        """Start the next attempt with the next stored option, after a decline, expiry or cancellation.

        Freshness (D-48, as clarified by D-75): only within FALLBACK_SECONDS of the recommendation, and only
        while the evidence behind the stored option is unchanged. ``still_valid(item, option)`` is the API's
        check against the published snapshot: it returns ``None`` when the option still stands, else the
        reason it went stale (a newer reported night, the report becoming too old, or a change in that
        shelter's own report). Otherwise the volunteer must search again."""
        now = time.time() if now is None else now
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] not in RETRYABLE:
            raise Conflict("You can try the next option only after a decline, expiry or cancellation.",
                           code="invalid_state")
        nxt = item["attempt"] + 1
        if nxt >= len(item["options"]):
            raise Conflict("No more options in this search. Search again to see what's new, or contact DUSIB.",
                           code="options_exhausted")
        made = item.get("decision_created_at", item["created_at"])
        option = item["options"][nxt]
        reason = "too_old" if now - made > FALLBACK_SECONDS else (still_valid(item, option) if still_valid else None)
        if reason:
            log.info(json.dumps({"event": "fallback_stale", "reason": reason, "attempt": nxt}))
            raise Conflict("These options are too old to use. Search again.", code="options_stale",
                           detail={"reason": reason})
        seq = _seq(item) + 1
        conf = check_confirmation(option, confirm, seq, now)
        expires = int(now) + REPLY_SECONDS
        self._tx([
            self._transition(item, "REQUESTED", now,
                             extra={"attempt": nxt, "attempt_seq": seq, "current": {**option, "confirmation": conf},
                                    "expires_at": expires, "tried": list(item.get("tried", [])) + [option["code"]]},
                             remove=("held_at", "extension")),
            self._event(ws, rid, now, "fallback", "volunteer",
                        {"shelter": option["code"], "attempt_seq": seq, "reply_by": expires, "confirmation": conf}),
            self._due(ws, rid, expires, seq),
        ])
        self._schedule(ws, rid, expires, seq)
        return self.get(ws, rid, now)

    def request_extension(self, ws: str, rid: str, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "HELD":
            raise Conflict("Only a held place can be extended.", code="invalid_state")
        if item.get("extension"):
            raise Conflict("An extension was already requested for this hold.", code="extension_used")
        self._tx([
            self._transition(item, "HELD", now, open_required=True, extra={"extension": "requested"}),
            self._event(ws, rid, now, "extension_requested", "volunteer", {"attempt_seq": _seq(item)}),
        ])
        return self.get(ws, rid, now)

    # ---------- caretaker actions (simulated in the demo) ----------

    def set_places(self, ws: str, code: str, free: int, expected_version: int, now: float | None = None,
                   limit: int = MAX_PLACES) -> dict:
        """Caretaker states how many beds are empty right now, *including* any held for WarmHandoff.

        ``expected_version`` is the pool version the caretaker started editing from (0 for a new pool). Any
        change since (another edit, a hold, a release, an arrival) makes this a conflict, never an overwrite.
        ``available`` is always ``free - held``, so a stale number can never re-open a held place.
        """
        now = time.time() if now is None else now
        if not 0 <= free <= limit:
            raise Conflict(f"Empty places must be between 0 and {limit} (the listed capacity).", code="invalid_places")
        self.sweep(ws, code, now)
        cur = self.pool(ws, code)
        version = int(cur["version"]) if cur else 0
        held = int(cur["held"]) if cur else 0
        if expected_version != version:
            raise Conflict("These numbers changed since you started editing. Check the new numbers.",
                           code="pool_changed", detail={"pool": cur})
        if free < held:
            raise Conflict(f"{held} places are held for WarmHandoff, so at least {held} must be empty.",
                           code="below_held", detail={"pool": cur})
        cond = {"ConditionExpression": "attribute_not_exists(pk)"} if cur is None else {
            "ConditionExpression": "version = :v AND held = :h",
            "ExpressionAttributeValues": _dump({":v": version, ":h": held})}
        try:
            self.client.put_item(
                TableName=self.table,
                Item=_dump({"pk": f"WS#{ws}", "sk": f"POOL#{code}", "code": code, "free": free, "held": held,
                            "available": free - held, "version": version + 1, "updated_at": int(now),
                            "ttl": int(now) + KEEP_SECONDS}),
                **cond,
            )
        except self.client.exceptions.ConditionalCheckFailedException as e:
            raise Conflict("These numbers changed since you started editing. Check the new numbers.",
                           code="pool_changed", detail={"pool": self.pool(ws, code)}) from e
        return self.pool(ws, code)

    def confirm(self, ws: str, rid: str, hold_minutes: int = HOLD_MINUTES, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "REQUESTED":
            raise Conflict(f"Can't hold places for a {item['state'].lower()} referral.", code="invalid_state")
        cur = item["current"]
        stored = cur.get("confirmation")
        if stored is None and cur.get("suitability_confirmed"):  # referrals created before P0
            stored = {"code": cur["code"], "suitability": True, "capacity": False}
        check_confirmation(cur, Confirmation(stored["code"], bool(stored.get("suitability")),
                                             bool(stored.get("capacity"))) if stored else None, _seq(item), now)
        code, n = cur["code"], item["places"]
        self.sweep(ws, code, now)  # overdue holds must not block these places
        if self.pool(ws, code) is None:
            raise Conflict("Save the number of empty places first.", code="no_pool")
        expires = int(now) + max(5, min(hold_minutes, 120)) * 60
        try:
            self._tx([
                self._transition(item, "HELD", now, open_required=True, extra={"expires_at": expires, "held_at": int(now)}),
                {"Update": {
                    "TableName": self.table, "Key": _dump({"pk": f"WS#{ws}", "sk": f"POOL#{code}"}),
                    "UpdateExpression": "SET available = available - :n, held = held + :n, version = version + :one",
                    "ConditionExpression": "available >= :n",
                    "ExpressionAttributeValues": _dump({":n": n, ":one": 1}),
                }},
                self._event(ws, rid, now, "held", "caretaker",
                            {"until": expires, "places": n, "attempt_seq": _seq(item)}, simulated=True),
                self._due(ws, rid, expires, _seq(item)),
                self._hold_marker(item, expires),
            ])
        except Conflict as e:
            if 1 in e.failed:
                raise Conflict("Not enough empty places to hold for this whole group.", code="not_enough_places") from e
            raise
        self._schedule(ws, rid, expires, _seq(item))
        return self.get(ws, rid, now)

    def decline(self, ws: str, rid: str, reason: str, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        if reason not in DECLINE_REASONS:
            raise Conflict("Choose one of the listed reasons.", code="invalid_reason")
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "REQUESTED":
            raise Conflict(f"Can't decline a {item['state'].lower()} referral.", code="invalid_state")
        self._tx([
            self._transition(item, "DECLINED", now, open_required=True),
            self._event(ws, rid, now, "declined", "caretaker",
                        {"reason": DECLINE_REASONS[reason], "reason_code": reason, "attempt_seq": _seq(item)},
                        simulated=True),
        ])
        return self.get(ws, rid, now)

    def grant_extension(self, ws: str, rid: str, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "HELD" or item.get("extension") != "requested":
            raise Conflict("There is no extension request to answer.", code="invalid_state")
        expires = item["expires_at"] + EXTENSION_MINUTES * 60
        self._tx([
            self._transition(item, "HELD", now, open_required=True, extra={"expires_at": expires, "extension": "granted"}),
            self._event(ws, rid, now, "extension_granted", "caretaker", {"until": expires, "attempt_seq": _seq(item)},
                        simulated=True),
            self._due(ws, rid, expires, _seq(item)),
            self._hold_marker(item, expires),
        ])
        self._schedule(ws, rid, expires, _seq(item))
        return self.get(ws, rid, now)

    def arrived(self, ws: str, rid: str, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "HELD":
            raise Conflict(f"Can't mark a {item['state'].lower()} referral as arrived.", code="invalid_state")
        self._tx([
            self._transition(item, "ARRIVED", now, open_required=True),
            {"Update": {  # the places are now occupied: no longer held, and no longer empty
                "TableName": self.table,
                "Key": _dump({"pk": f"WS#{ws}", "sk": f"POOL#{item['current']['code']}"}),
                "UpdateExpression": "SET held = held - :n, #f = #f - :n, version = version + :one",
                "ConditionExpression": "held >= :n AND #f >= :n",
                "ExpressionAttributeNames": {"#f": "free"},
                "ExpressionAttributeValues": _dump({":n": item["places"], ":one": 1}),
            }},
            self._event(ws, rid, now, "arrived", "caretaker", {"attempt_seq": _seq(item)}, simulated=True),
            self._remove_hold(item),
        ])
        return self.get(ws, rid, now)

    # ---------- expiry (lazy, scheduled and reconciled: P0-F) ----------

    def expire_due(self, ws: str, rid: str, now: float | None = None, attempt_seq: int | None = None,
                   deadline: int | None = None) -> dict | None:
        """Scheduler target. Idempotent: it only expires what is overdue *now* against the stored deadline, so
        duplicate, late and previous-attempt events cannot change newer state."""
        try:
            item = self._get_raw(ws, rid)
        except NotFound:
            return None
        if attempt_seq is not None and attempt_seq != _seq(item):
            log.info(json.dumps({"event": "stale_expiry_event", "attempt_seq": attempt_seq, "current": _seq(item)}))
            return item
        if deadline is not None and deadline != item["expires_at"]:
            return item
        now = time.time() if now is None else now
        if item["state"] in OPEN and item["expires_at"] <= now:
            self._expire(item, now)
            try:
                item = self._get_raw(ws, rid)
            except NotFound:
                return None
        return item

    def reconcile(self, now: float | None = None, limit: int = DUE_BATCH) -> dict:
        """Recovery layer: handle DUE markers whose deadline has passed (a bounded query, never a scan).

        Each marker is written in the same transaction as its deadline, so a schedule that was never created,
        a delayed or lost invocation, or a crash after commit is still found here."""
        from botocore.exceptions import BotoCoreError, ClientError

        now = time.time() if now is None else now
        cursor_key = _dump({"pk": "RECONCILE", "sk": "CURSOR"})
        cursor = self.client.get_item(TableName=self.table, Key=cursor_key, ConsistentRead=True).get("Item", {})
        start = {"ExclusiveStartKey": _dump({"pk": "DUE", "sk": cursor["after"]["S"]})} if "after" in cursor else {}
        resp = self.client.query(
            TableName=self.table, KeyConditionExpression="pk = :pk AND sk <= :hi",
            ExpressionAttributeValues=_dump({":pk": "DUE", ":hi": f"{int(now):010d}~"}), Limit=limit,
            ConsistentRead=True, **start)
        done = expired = 0
        for raw in resp.get("Items", []):
            m = _load(raw)
            try:
                try:
                    before = self._get_raw(m["ws"], m["rid"])["state"]
                except NotFound:
                    before = None
                deadline = int(m["sk"].split("#", 1)[0])
                after = self.expire_due(m["ws"], m["rid"], now, m["attempt_seq"], deadline)
                if before in OPEN and after and after["state"] == "EXPIRED":
                    expired += 1
                if (after and after["state"] in OPEN and _seq(after) == m["attempt_seq"]
                        and after["expires_at"] == deadline):
                    continue  # the current obligation still exists; retry on the next pass
                self.client.delete_item(TableName=self.table, Key=_dump({"pk": "DUE", "sk": m["sk"]}))
                done += 1
            except (Busy, Conflict, BotoCoreError, ClientError) as e:
                log.warning(json.dumps({"event": "reconcile_deferred", "category": type(e).__name__}))
        if "LastEvaluatedKey" in resp:
            self.client.put_item(TableName=self.table, Item={**cursor_key, "after": resp["LastEvaluatedKey"]["sk"]})
        else:
            self.client.delete_item(TableName=self.table, Key=cursor_key)
        return {"markers": done, "expired": expired, "more": "LastEvaluatedKey" in resp}

    def _expire(self, item: dict, now: float) -> None:
        ops = [{"Update": {
            "TableName": self.table, "Key": _dump({"pk": item["pk"], "sk": item["sk"]}),
            "UpdateExpression": "SET #s = :new, version = version + :one, updated_at = :now",
            "ConditionExpression": "version = :v AND #s = :old AND expires_at <= :now",
            "ExpressionAttributeNames": {"#s": "state"},
            "ExpressionAttributeValues": _dump({":new": "EXPIRED", ":one": 1, ":now": int(now), ":v": item["version"],
                                                ":old": item["state"]}),
        }}]
        if item["state"] == "HELD":
            ops.append(self._release(item))
            ops.append(self._remove_hold(item))
        ops.append(self._event(item["workspace"], item["id"], now, "expired", "system",
                               {"was": item["state"].lower(), "attempt_seq": _seq(item)}))
        try:
            self._tx(ops)
        except (Conflict, Busy):
            pass  # someone else expired or changed it first; the caller re-reads

    # ---------- helpers ----------

    def _refs(self, ws: str) -> list[dict]:
        params = dict(TableName=self.table, KeyConditionExpression="pk = :pk AND begins_with(sk, :p)",
                      ExpressionAttributeValues=_dump({":pk": f"WS#{ws}", ":p": "REF#"}),
                      Limit=SWEEP_LIMIT, ConsistentRead=True)
        items = []
        for _ in range(MAX_SWEEP_PAGES):
            resp = self.client.query(**params)
            items.extend(_load(i) for i in resp.get("Items", []))
            if not resp.get("LastEvaluatedKey"):
                return items
            params["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        raise Busy("This workspace has too many referrals to check safely. Retry shortly.")

    def _get_raw(self, ws: str, rid: str) -> dict:
        r = self.client.get_item(TableName=self.table, Key=_dump({"pk": f"WS#{ws}", "sk": f"REF#{rid}"}),
                                 ConsistentRead=True)
        if "Item" not in r:
            raise NotFound(rid)
        return _load(r["Item"])

    def _transition(self, item: dict, state: str, now: float, open_required: bool = False,
                    extra: dict | None = None, remove: tuple[str, ...] = ()) -> dict:
        if state not in TRANSITIONS[item["state"]]:
            raise Conflict(f"Can't go from {item['state'].lower()} to {state.lower()}.", code="invalid_state")
        sets = ["#s = :new", "version = version + :one", "updated_at = :now"]
        values: dict[str, Any] = {":new": state, ":one": 1, ":now": int(now), ":v": item["version"],
                                  ":old": item["state"]}
        names = {"#s": "state"}
        for i, (k, v) in enumerate((extra or {}).items()):
            sets.append(f"#x{i} = :x{i}")
            names[f"#x{i}"] = k
            values[f":x{i}"] = _num(v)
        rem = []
        for i, k in enumerate(remove):
            names[f"#r{i}"] = k
            rem.append(f"#r{i}")
        cond = "version = :v AND #s = :old"
        if open_required:
            cond += " AND expires_at > :now"
        return {"Update": {
            "TableName": self.table, "Key": _dump({"pk": item["pk"], "sk": item["sk"]}),
            "UpdateExpression": "SET " + ", ".join(sets) + (" REMOVE " + ", ".join(rem) if rem else ""),
            "ConditionExpression": cond, "ExpressionAttributeNames": names,
            "ExpressionAttributeValues": {k: _ser.serialize(v) for k, v in values.items()},
        }}

    def _release(self, item: dict) -> dict:
        return {"Update": {
            "TableName": self.table, "Key": _dump({"pk": item["pk"], "sk": f"POOL#{item['current']['code']}"}),
            "UpdateExpression": "SET available = available + :n, held = held - :n, version = version + :one",
            "ConditionExpression": "held >= :n",
            "ExpressionAttributeValues": _dump({":n": item["places"], ":one": 1}),
        }}

    def _due(self, ws: str, rid: str, at: int, seq: int) -> dict:
        return {"Put": {"TableName": self.table, "Item": _dump({
            "pk": "DUE", "sk": f"{int(at):010d}#{ws}#{rid}#{seq}", "ws": ws, "rid": rid, "attempt_seq": seq,
            "ttl": int(at) + KEEP_SECONDS})}}

    def _hold_marker(self, item: dict, deadline: int) -> dict:
        return {"Put": {"TableName": self.table, "Item": _dump({
            "pk": item["pk"], "sk": f"HOLD#{item['current']['code']}#{item['id']}",
            "rid": item["id"], "places": item["places"], "attempt_seq": _seq(item), "deadline": deadline,
            "ttl": item["ttl"],
        })}}

    def _remove_hold(self, item: dict) -> dict:
        return {"Delete": {"TableName": self.table, "Key": _dump({
            "pk": item["pk"], "sk": f"HOLD#{item['current']['code']}#{item['id']}",
        })}}

    def _event(self, ws: str, rid: str, now: float, kind: str, actor: str, detail: dict,
               simulated: bool = False) -> dict:
        ms = int(now * 1000)
        return {"Put": {
            "TableName": self.table,
            "Item": _dump(_num({"pk": f"WS#{ws}#REF#{rid}", "sk": f"EV#{ms:013d}#{secrets.token_hex(3)}",
                                "type": kind, "at": int(now), "actor": actor,
                                "detail": {k: v for k, v in detail.items() if v is not None},
                                "simulated": simulated, "ttl": int(now) + KEEP_SECONDS})),
            "ConditionExpression": "attribute_not_exists(pk)",  # append-only
        }}

    def _tx(self, ops: list[dict]) -> None:
        from botocore.exceptions import ClientError

        try:
            self.client.transact_write_items(TransactItems=ops)
        except self.client.exceptions.TransactionCanceledException as e:
            reasons = e.response.get("CancellationReasons", [])
            failed = tuple(i for i, r in enumerate(reasons) if r.get("Code") == "ConditionalCheckFailed")
            if not failed and any(r.get("Code") in ("TransactionConflict", "ThrottlingError") for r in reasons):
                raise Busy("Another change to the same record is in progress. Retry.") from e
            raise Conflict("The referral changed. Reload and try again.", failed) from e
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in (
                    "ThrottlingException", "ProvisionedThroughputExceededException",
                    "TransactionInProgressException", "RequestLimitExceeded"):
                raise Busy("The store is busy. Retry.") from e
            raise

    def _schedule(self, ws: str, rid: str, at: int, seq: int) -> None:
        if not self.schedule:
            return
        try:
            self.schedule(ws, rid, at, seq)
        except Exception as e:  # noqa: BLE001 - the DUE marker and lazy expiry still guarantee recovery
            log.error(json.dumps({"event": "schedule_failed", "error": type(e).__name__, "at": at, "attempt_seq": seq}))


def _seq(item: dict) -> int:
    return int(item.get("attempt_seq", item.get("attempt", 0) + 1))


def _strip(item: dict) -> dict:
    return {k: v for k, v in item.items() if k not in ("pk", "sk", "ttl")}
