"""Referral state machine on DynamoDB (single table, workspace-keyed).

States
  REQUESTED  waiting for the caretaker to answer, until expires_at
  HELD       caretaker confirmed; places held until expires_at
  ARRIVED    caretaker marked the group as arrived (terminal)
  DECLINED   caretaker said no
  EXPIRED    no answer, or the hold ran out
  CANCELLED  volunteer cancelled
From DECLINED / EXPIRED / CANCELLED the volunteer may fall back to the next option.

Guarantees
* Every transition is one DynamoDB transaction: a version-conditioned update of
  the referral plus an append-only audit event (and the place pool, for holds).
* Expiry is checked against ``expires_at`` inside the condition expression, on
  every read and write ("lazy expiry"). EventBridge Scheduler one-time schedules
  are only a backstop for referrals nobody looks at; TTL only cleans up.
* Places can never be over-held: the pool's ``available`` is decremented with a
  condition ``available >= :n`` inside the same transaction.
* Keys start with the workspace, and every call takes the workspace from the
  verified session, so demo sessions cannot touch each other's data.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any, Callable

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

REPLY_SECONDS = int(os.environ.get("REPLY_SECONDS", "180"))
HOLD_MINUTES = int(os.environ.get("HOLD_MINUTES", "30"))
EXTENSION_MINUTES = 15
KEEP_SECONDS = 3 * 24 * 3600  # TTL clean-up of demo data
OPEN = ("REQUESTED", "HELD")
RETRYABLE = ("DECLINED", "EXPIRED", "CANCELLED")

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
    """The referral is not in a state that allows this action (HTTP 409)."""

    def __init__(self, message: str, failed: tuple[int, ...] = ()):
        super().__init__(message)
        self.failed = failed  # indexes of transaction items whose condition failed


class NotFound(Exception):
    pass


@dataclass
class Store:
    client: Any
    table: str
    schedule: Callable[[str, str, int], None] | None = None  # (workspace, referral_id, at_epoch)

    # ---------- reads ----------

    def get(self, ws: str, rid: str, now: float | None = None, with_events: bool = True) -> dict:
        now = now or time.time()
        item = self._get_raw(ws, rid)
        if item["state"] in OPEN and item["expires_at"] <= now:
            self._expire(item, now)
            item = self._get_raw(ws, rid)
        if with_events:
            item["events"] = self.events(ws, rid)
        return item

    def list(self, ws: str, now: float | None = None) -> list[dict]:
        now = now or time.time()
        resp = self.client.query(
            TableName=self.table,
            KeyConditionExpression="pk = :pk AND begins_with(sk, :p)",
            ExpressionAttributeValues=_dump({":pk": f"WS#{ws}", ":p": "REF#"}),
        )
        out = []
        for raw in resp.get("Items", []):
            item = _load(raw)
            if item["state"] in OPEN and item["expires_at"] <= now:
                self._expire(item, now)
                item = self._get_raw(ws, item["id"])
            out.append(item)
        return sorted(out, key=lambda r: r["created_at"], reverse=True)

    def events(self, ws: str, rid: str) -> list[dict]:
        resp = self.client.query(
            TableName=self.table,
            KeyConditionExpression="pk = :pk",
            ExpressionAttributeValues=_dump({":pk": f"WS#{ws}#REF#{rid}"}),
        )
        return [_strip(_load(i)) for i in resp.get("Items", [])]

    def pool(self, ws: str, code: str) -> dict | None:
        r = self.client.get_item(TableName=self.table, Key=_dump({"pk": f"WS#{ws}", "sk": f"POOL#{code}"}),
                                 ConsistentRead=True)
        return _strip(_load(r["Item"])) if "Item" in r else None

    # ---------- volunteer actions ----------

    def create(self, ws: str, intake: dict, options: list[dict], choice: int, now: float | None = None) -> dict:
        now = now or time.time()
        if not 0 <= choice < len(options):
            raise Conflict("no such option")
        rid = "ref_" + secrets.token_urlsafe(9)
        item = {
            "pk": f"WS#{ws}", "sk": f"REF#{rid}", "id": rid, "workspace": ws,
            "state": "REQUESTED", "version": 1, "attempt": choice,
            "created_at": int(now), "updated_at": int(now),
            "expires_at": int(now) + REPLY_SECONDS, "intake": intake, "options": options,
            "current": options[choice], "places": intake["group_size"], "ttl": int(now) + KEEP_SECONDS,
        }
        self._tx([
            {"Put": {"TableName": self.table, "Item": _dump(_num(item)),
                     "ConditionExpression": "attribute_not_exists(pk)"}},
            self._event(ws, rid, now, "requested", "volunteer",
                        {"shelter": options[choice]["code"], "reply_by": item["expires_at"]}),
        ])
        self._schedule(ws, rid, item["expires_at"])
        return self.get(ws, rid, now)

    def cancel(self, ws: str, rid: str, now: float | None = None) -> dict:
        now = now or time.time()
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] not in OPEN:
            raise Conflict(f"cannot cancel a {item['state'].lower()} referral")
        ops = [self._transition(item, "CANCELLED", now, open_required=True)]
        if item["state"] == "HELD":
            ops.append(self._release(item))
        ops.append(self._event(ws, rid, now, "cancelled", "volunteer", {}))
        self._tx(ops)
        return self.get(ws, rid, now)

    def fallback(self, ws: str, rid: str, now: float | None = None) -> dict:
        """Move to the next listed option after a decline, expiry or cancellation."""
        now = now or time.time()
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] not in RETRYABLE:
            raise Conflict("fallback is only possible after a decline, expiry or cancellation")
        nxt = item["attempt"] + 1
        if nxt >= len(item["options"]):
            raise Conflict("no more options; start a new search")
        option = item["options"][nxt]
        expires = int(now) + REPLY_SECONDS
        self._tx([
            self._transition(item, "REQUESTED", now, extra={"attempt": nxt, "current": option, "expires_at": expires}),
            self._event(ws, rid, now, "fallback", "volunteer", {"shelter": option["code"], "reply_by": expires}),
        ])
        self._schedule(ws, rid, expires)
        return self.get(ws, rid, now)

    def request_extension(self, ws: str, rid: str, now: float | None = None) -> dict:
        now = now or time.time()
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "HELD":
            raise Conflict("only a held place can be extended")
        if item.get("extension"):
            raise Conflict("an extension was already requested")
        self._tx([
            self._transition(item, "HELD", now, open_required=True, extra={"extension": "requested"}),
            self._event(ws, rid, now, "extension_requested", "volunteer", {}),
        ])
        return self.get(ws, rid, now)

    # ---------- caretaker actions (simulated in the demo) ----------

    def set_places(self, ws: str, code: str, free: int, now: float | None = None) -> dict:
        """Caretaker states how many places are free right now (not counting holds)."""
        now = now or time.time()
        if not 0 <= free <= 500:
            raise Conflict("places must be between 0 and 500")
        for _ in range(5):
            cur = self.pool(ws, code)
            held = cur["held"] if cur else 0
            try:
                self.client.put_item(
                    TableName=self.table,
                    Item=_dump({"pk": f"WS#{ws}", "sk": f"POOL#{code}", "free": free, "held": held,
                                "available": free, "updated_at": int(now), "ttl": int(now) + KEEP_SECONDS}),
                    ConditionExpression="attribute_not_exists(pk) OR held = :h",
                    ExpressionAttributeValues=_dump({":h": held}),
                )
                return self.pool(ws, code)
            except self.client.exceptions.ConditionalCheckFailedException:
                continue
        raise Conflict("places changed while updating; try again")

    def confirm(self, ws: str, rid: str, hold_minutes: int = HOLD_MINUTES, now: float | None = None) -> dict:
        now = now or time.time()
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "REQUESTED":
            raise Conflict(f"cannot confirm a {item['state'].lower()} referral")
        code, n = item["current"]["code"], item["places"]
        if self.pool(ws, code) is None:
            raise Conflict("set the number of free places first")
        expires = int(now) + max(5, min(hold_minutes, 120)) * 60
        try:
            self._tx([
                self._transition(item, "HELD", now, open_required=True, extra={"expires_at": expires, "held_at": int(now)}),
                {"Update": {
                    "TableName": self.table, "Key": _dump({"pk": f"WS#{ws}", "sk": f"POOL#{code}"}),
                    "UpdateExpression": "SET available = available - :n, held = held + :n",
                    "ConditionExpression": "available >= :n",
                    "ExpressionAttributeValues": _dump({":n": n}),
                }},
                self._event(ws, rid, now, "held", "caretaker", {"until": expires, "places": n}, simulated=True),
            ])
        except Conflict as e:
            if 1 in e.failed:
                raise Conflict("not enough free places to hold for this group") from e
            raise
        self._schedule(ws, rid, expires)
        return self.get(ws, rid, now)

    def decline(self, ws: str, rid: str, reason: str, now: float | None = None) -> dict:
        now = now or time.time()
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "REQUESTED":
            raise Conflict(f"cannot decline a {item['state'].lower()} referral")
        self._tx([
            self._transition(item, "DECLINED", now, open_required=True),
            self._event(ws, rid, now, "declined", "caretaker", {"reason": reason[:80]}, simulated=True),
        ])
        return self.get(ws, rid, now)

    def grant_extension(self, ws: str, rid: str, now: float | None = None) -> dict:
        now = now or time.time()
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "HELD" or item.get("extension") != "requested":
            raise Conflict("no extension request to answer")
        expires = item["expires_at"] + EXTENSION_MINUTES * 60
        self._tx([
            self._transition(item, "HELD", now, open_required=True, extra={"expires_at": expires, "extension": "granted"}),
            self._event(ws, rid, now, "extension_granted", "caretaker", {"until": expires}, simulated=True),
        ])
        self._schedule(ws, rid, expires)
        return self.get(ws, rid, now)

    def arrived(self, ws: str, rid: str, now: float | None = None) -> dict:
        now = now or time.time()
        item = self.get(ws, rid, now, with_events=False)
        if item["state"] != "HELD":
            raise Conflict(f"cannot mark a {item['state'].lower()} referral as arrived")
        self._tx([
            self._transition(item, "ARRIVED", now, open_required=True),
            {"Update": {  # the place is now occupied: no longer held, not returned
                "TableName": self.table,
                "Key": _dump({"pk": f"WS#{ws}", "sk": f"POOL#{item['current']['code']}"}),
                "UpdateExpression": "SET held = held - :n", "ExpressionAttributeValues": _dump({":n": item["places"]}),
            }},
            self._event(ws, rid, now, "arrived", "caretaker", {}, simulated=True),
        ])
        return self.get(ws, rid, now)

    # ---------- expiry (lazy and scheduled) ----------

    def expire_due(self, ws: str, rid: str, now: float | None = None) -> dict | None:
        try:
            return self.get(ws, rid, now, with_events=False)
        except NotFound:
            return None

    def _expire(self, item: dict, now: float) -> None:
        ops = [{"Update": {
            "TableName": self.table, "Key": _dump({"pk": item["pk"], "sk": item["sk"]}),
            "UpdateExpression": "SET #s = :new, version = version + :one, updated_at = :now",
            "ConditionExpression": "version = :v AND expires_at <= :now",
            "ExpressionAttributeNames": {"#s": "state"},
            "ExpressionAttributeValues": _dump({":new": "EXPIRED", ":one": 1, ":now": int(now), ":v": item["version"]}),
        }}]
        if item["state"] == "HELD":
            ops.append(self._release(item))
        ops.append(self._event(item["workspace"], item["id"], now, "expired", "system",
                               {"was": item["state"].lower()}))
        try:
            self._tx(ops)
        except Conflict:
            pass  # someone else expired or changed it first; the re-read shows the result

    # ---------- idempotency ----------

    def idem_get(self, ws: str, key: str) -> dict | None:
        r = self.client.get_item(TableName=self.table, Key=_dump({"pk": f"WS#{ws}", "sk": f"IDEM#{key}"}),
                                 ConsistentRead=True)
        return json.loads(_load(r["Item"])["response"]) if "Item" in r else None

    def idem_put(self, ws: str, key: str, response: dict, now: float | None = None) -> bool:
        now = now or time.time()
        try:
            self.client.put_item(
                TableName=self.table,
                Item=_dump({"pk": f"WS#{ws}", "sk": f"IDEM#{key}", "response": json.dumps(response, default=str),
                            "ttl": int(now) + 24 * 3600}),
                ConditionExpression="attribute_not_exists(pk)",
            )
            return True
        except self.client.exceptions.ConditionalCheckFailedException:
            return False

    # ---------- helpers ----------

    def _get_raw(self, ws: str, rid: str) -> dict:
        r = self.client.get_item(TableName=self.table, Key=_dump({"pk": f"WS#{ws}", "sk": f"REF#{rid}"}),
                                 ConsistentRead=True)
        if "Item" not in r:
            raise NotFound(rid)
        return _load(r["Item"])

    def _transition(self, item: dict, state: str, now: float, open_required: bool = False,
                    extra: dict | None = None) -> dict:
        sets = ["#s = :new", "version = version + :one", "updated_at = :now"]
        values = {":new": state, ":one": 1, ":now": int(now), ":v": item["version"]}
        names = {"#s": "state"}
        for i, (k, v) in enumerate((extra or {}).items()):
            sets.append(f"#x{i} = :x{i}")
            names[f"#x{i}"] = k
            values[f":x{i}"] = _num(v)
        cond = "version = :v"
        if open_required:
            cond += " AND expires_at > :now"
        return {"Update": {
            "TableName": self.table, "Key": _dump({"pk": item["pk"], "sk": item["sk"]}),
            "UpdateExpression": "SET " + ", ".join(sets), "ConditionExpression": cond,
            "ExpressionAttributeNames": names, "ExpressionAttributeValues": _dump(values),
        }}

    def _release(self, item: dict) -> dict:
        return {"Update": {
            "TableName": self.table, "Key": _dump({"pk": item["pk"], "sk": f"POOL#{item['current']['code']}"}),
            "UpdateExpression": "SET available = available + :n, held = held - :n",
            "ExpressionAttributeValues": _dump({":n": item["places"]}),
        }}

    def _event(self, ws: str, rid: str, now: float, kind: str, actor: str, detail: dict,
               simulated: bool = False) -> dict:
        ms = int(now * 1000)
        return {"Put": {
            "TableName": self.table,
            "Item": _dump(_num({"pk": f"WS#{ws}#REF#{rid}", "sk": f"EV#{ms:013d}#{secrets.token_hex(3)}",
                                "type": kind, "at": int(now), "actor": actor, "detail": detail,
                                "simulated": simulated, "ttl": int(now) + KEEP_SECONDS})),
            "ConditionExpression": "attribute_not_exists(pk)",  # append-only
        }}

    def _tx(self, ops: list[dict]) -> None:
        try:
            self.client.transact_write_items(TransactItems=ops)
        except self.client.exceptions.TransactionCanceledException as e:
            reasons = e.response.get("CancellationReasons", [])
            failed = tuple(i for i, r in enumerate(reasons) if r.get("Code") == "ConditionalCheckFailed")
            raise Conflict("the referral changed; reload and try again", failed) from e

    def _schedule(self, ws: str, rid: str, at: int) -> None:
        if self.schedule:
            try:
                self.schedule(ws, rid, at)
            except Exception:  # lazy expiry still guarantees correctness
                pass


def _strip(item: dict) -> dict:
    return {k: v for k, v in item.items() if k not in ("pk", "sk", "ttl")}
