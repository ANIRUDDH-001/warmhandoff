"""Fetch → sanitise → parse → validate → persist → publish.

The published snapshot is only switched after both S3 objects are written and
validation passed. The switch is a conditional write of the CURRENT pointer in
DynamoDB, so readers see either the old complete snapshot or the new complete
one, never a partial state. Any failure leaves the last-known-good snapshot live.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ..domain.suitability import labels_from_name
from .parse import IST, Report, parse_report
from .sanitise import sanitise
from .validate import timestamp_plausible, validate_report

log = logging.getLogger(__name__)

SOURCE_URL = "https://www.delhishelterboard.in/occupancy-report/"
USER_AGENT = "WarmHandoff/0.1 (hackathon project; fetches at most every 3 hours)"
MIN_FETCH_INTERVAL = 3 * 3600 - 300
MAX_BYTES = 5_000_000
COORDS = Path(__file__).resolve().parent.parent / "data" / "coords.json"


def fetch(url: str = SOURCE_URL, timeout: float = 25) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (fixed https URL)
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("page larger than expected")
    return body.decode("utf-8", "replace")


def load_coords() -> dict:
    return json.loads(COORDS.read_text()) if COORDS.exists() else {}


def build_snapshot(report: Report, coords: dict, snapshot_id: str, warnings: list[str]) -> dict:
    """Plain JSON the API serves. Night counts only; unknown stays null."""
    last = report.nights[-1]
    shelters = []
    for s in report.shelters:
        c = coords.get(str(s.nsid), {})
        nights = []
        for o in s.observations:
            if o.period != "night":
                continue
            ok = o.reported_at is not None and timestamp_plausible(o, report)
            nights.append({
                "night": o.observed_night.isoformat(),
                "count": o.count,
                "reported_at": o.reported_at.isoformat() if ok else None,
            })
        lab = labels_from_name(s.name)
        shelters.append({
            "code": s.code, "nsid": s.nsid, "name": s.name, "type": s.shelter_type,
            "capacity": s.capacity, "lat": c.get("lat"), "lng": c.get("lng"),
            "coord_source": c.get("source", "missing"),
            "labels": {k: v for k, v in vars(lab).items() if v},
            "nights": nights,
        })

    def night_count(sh, d=last.isoformat()):
        return next((n["count"] for n in sh["nights"] if n["night"] == d), None)

    reporting = [s for s in shelters if night_count(s) is not None]
    by_type = []
    for t in ("rcc", "porta_cabin", "tent", "special_drive", "temporary", "summer"):
        rows = [s for s in shelters if s["type"] == t]
        rep = [s for s in rows if night_count(s) is not None]
        by_type.append({
            "type": t, "locations": len(rows), "capacity": sum(s["capacity"] for s in rows),
            "reporting": len(rep), "reporting_capacity": sum(s["capacity"] for s in rep),
            "occupied": sum(night_count(s) for s in rep),
        })
    return {
        "snapshot_id": snapshot_id,
        "source": SOURCE_URL,
        "page_generated_at": report.page_generated_at.isoformat(),
        "fetched_at": report.fetched_at.isoformat(),
        "nights": [d.isoformat() for d in report.nights],
        "last_night": last.isoformat(),
        "summary": {
            "shelters": len(shelters),
            "capacity": sum(s["capacity"] for s in shelters),
            "reporting": len(reporting),
            "reporting_capacity": sum(s["capacity"] for s in reporting),
            "occupied": sum(night_count(s) for s in reporting),
            "silent_all_week": sum(1 for s in shelters if all(n["count"] is None for n in s["nights"])),
            "over_capacity_last_night": sum(1 for s in reporting if night_count(s) > s["capacity"]),
            "with_location": sum(1 for s in shelters if s["lat"] is not None),
            "by_type": by_type,
        },
        "warnings": warnings[:50],
        "shelters": shelters,
    }


MAX_CELL_REGRESSION = 0.05  # share of previously reported cells that may vanish before a page counts as partial


def snapshot_meta(snap: dict) -> dict:
    """What the publication policy compares. ``page_generated_at`` is not used: DUSIB sets it to the request
    time (D-24), so it says nothing about how new the data is. The per-cell report times do."""
    times = [n["reported_at"] for s in snap["shelters"] for n in s["nights"] if n["reported_at"]]
    cells = {(s["code"], n["night"]): (n["count"], n["reported_at"])
             for s in snap["shelters"] for n in s["nights"] if n["count"] is not None}
    semantic = json.dumps(sorted(snap["shelters"], key=lambda x: x["code"]), sort_keys=True, separators=(",", ":"))
    return {"last_night": snap["last_night"], "nights": list(snap["nights"]), "frontier": max(times) if times else "",
            "cells": len(cells),
            "semantic_hash": hashlib.sha256(semantic.encode()).hexdigest()[:16], "_cells": cells}


def publication_decision(old: dict | None, new: dict, old_cells: dict | None) -> tuple[str, str]:
    """('publish' | 'skip' | 'reject', reason). Monotonic: never replaces newer evidence with older evidence.

    * an older observed night, or an older newest report on the same night  -> reject (stale page or cache)
    * identical counts, capacities and report times                          -> skip (nothing new)
    * many previously reported cells now missing on overlapping nights       -> reject (partial page)
    * changed values with the same or newer report frontier                  -> publish (DUSIB correction)
    Missing stays missing: a vanished cell is never read as zero."""
    if not old or "last_night" not in old:
        return "publish", "first snapshot with publication metadata"
    if new["last_night"] < old["last_night"]:
        return "reject", f"older night {new['last_night']} < {old['last_night']}"
    if new["last_night"] == old["last_night"] and new["frontier"] < old.get("frontier", ""):
        return "reject", "older newest report on the same night"
    if new["semantic_hash"] == old.get("semantic_hash"):
        return "skip", "unchanged"
    if old_cells:
        overlap = [k for k in old_cells if k[1] in new["nights"]]  # nights both pages cover
        gone = [k for k in overlap if k not in new["_cells"]]
        if overlap and len(gone) / len(overlap) > MAX_CELL_REGRESSION:
            return "reject", f"partial report: {len(gone)} of {len(overlap)} reported cells missing"
        for key in overlap:
            previous = old_cells[key]
            current = new["_cells"].get(key)
            if isinstance(previous, tuple) and previous[1]:
                if current is None:
                    return "reject", "previously timestamped shelter-night disappeared"
                if not current[1] or datetime.fromisoformat(current[1]) < datetime.fromisoformat(previous[1]):
                    return "reject", "older report timestamp for an overlapping shelter-night"
    return "publish", "newer or corrected report"


class Publisher:
    def __init__(self, s3, ddb, bucket: str, table: str):
        self.s3, self.ddb, self.bucket, self.table = s3, ddb, bucket, table

    def current(self) -> dict | None:
        r = self.ddb.get_item(TableName=self.table, Key={"pk": {"S": "CURRENT"}, "sk": {"S": "SNAPSHOT"}},
                              ConsistentRead=True)
        if "Item" not in r:
            return None
        i = r["Item"]
        out = {"snapshot_id": i["snapshot_id"]["S"], "version": int(i["version"]["N"]),
               "fetched_at": float(i["fetched_at"]["N"]), "content_hash": i.get("content_hash", {}).get("S")}
        for k in ("last_night", "frontier", "semantic_hash"):
            if k in i:
                out[k] = i[k]["S"]
        return out

    def cells(self, sid: str) -> dict:
        snap = json.loads(self.s3.get_object(Bucket=self.bucket, Key=f"snapshots/{sid}.json")["Body"].read())
        return snapshot_meta(snap)["_cells"]

    def record_attempt(self, ok: bool, message: str, now: float) -> None:
        self.ddb.put_item(TableName=self.table, Item={
            "pk": {"S": "INGEST"}, "sk": {"S": "LAST"}, "ok": {"BOOL": ok},
            "message": {"S": message[:300]}, "at": {"N": str(int(now))},
        })

    def publish(self, snapshot: dict, sanitised_html: str, content_hash: str, now: float,
                expected: dict | None = None, meta: dict | None = None) -> str:
        """Write the snapshot, then move the CURRENT pointer only if it is still the version read at the start
        of the run (a concurrent publisher that got there first wins; this one loses cleanly)."""
        sid = snapshot["snapshot_id"]
        body = json.dumps(snapshot, separators=(",", ":")).encode()
        self.s3.put_object(Bucket=self.bucket, Key=f"snapshots/{sid}.json", Body=body,
                           ContentType="application/json")
        self.s3.put_object(Bucket=self.bucket, Key=f"sanitised/{sid}.html.gz",
                           Body=gzip.compress(sanitised_html.encode()), ContentType="text/html",
                           ContentEncoding="gzip")
        cur = expected
        item = {
            "pk": {"S": "CURRENT"}, "sk": {"S": "SNAPSHOT"}, "snapshot_id": {"S": sid},
            "version": {"N": str((cur["version"] if cur else 0) + 1)}, "fetched_at": {"N": str(int(now))},
            "content_hash": {"S": content_hash}, "page_generated_at": {"S": snapshot["page_generated_at"]},
        }
        for k in ("last_night", "frontier", "semantic_hash"):
            if meta and meta.get(k) is not None:
                item[k] = {"S": meta[k]}
        if cur:
            self.ddb.put_item(TableName=self.table, Item=item, ConditionExpression="version = :v",
                              ExpressionAttributeValues={":v": {"N": str(cur["version"])}})
        else:
            self.ddb.put_item(TableName=self.table, Item=item, ConditionExpression="attribute_not_exists(pk)")
        return sid


def run(publisher: Publisher, fetcher=fetch, now: float | None = None, force: bool = False) -> dict:
    now = now or time.time()
    cur = publisher.current()
    if cur and not force and now - cur["fetched_at"] < MIN_FETCH_INTERVAL:
        return {"status": "skipped", "reason": "fetched recently", "snapshot_id": cur["snapshot_id"]}
    try:
        raw = fetcher()
        clean = sanitise(raw)
        del raw  # the contact-bearing page never leaves this function
        fetched_at = datetime.fromtimestamp(now, timezone.utc)
        report = parse_report(clean, fetched_at)
        result = validate_report(report, clean)
        if not result.ok:
            raise ValueError("validation failed: " + "; ".join(result.errors[:5]))
        digest = hashlib.sha256(clean.encode()).hexdigest()[:16]
        sid = fetched_at.astimezone(IST).strftime("%Y%m%dT%H%M") + "-" + digest[:6]
        snap = build_snapshot(report, load_coords(), sid, result.warnings)
        meta = snapshot_meta(snap)
        # Include metadata in object identity so a coordinate or label correction cannot overwrite a published object.
        sid = f"{sid}-{meta['semantic_hash'][:8]}"
        snap["snapshot_id"] = sid
        old_cells = None
        if cur:
            old_cells = publisher.cells(cur["snapshot_id"])
        action, reason = publication_decision(cur, meta, old_cells)
        if action != "publish" and not (force and action == "skip"):
            log.info(json.dumps({"event": "ingest_" + action, "reason": reason}))
            publisher.record_attempt(action == "skip", f"{action}: {reason}", now)
            return {"status": "unchanged" if action == "skip" else "rejected", "reason": reason,
                    "snapshot_id": cur["snapshot_id"] if cur else None}
        try:
            publisher.publish(snap, clean, digest, now, expected=cur, meta=meta)
        except publisher.ddb.exceptions.ConditionalCheckFailedException:
            log.info(json.dumps({"event": "ingest_lost_race"}))
            publisher.record_attempt(True, "lost race: another run published first", now)
            return {"status": "lost_race", "snapshot_id": (publisher.current() or {}).get("snapshot_id")}
        publisher.record_attempt(True, f"published {sid} ({reason})", now)
        return {"status": "published", "snapshot_id": sid, "warnings": len(result.warnings), "reason": reason}
    except Exception as e:  # keep last-known-good; record why
        log.warning("ingest failed: %s", type(e).__name__)
        publisher.record_attempt(False, f"{type(e).__name__}: {e}", now)
        return {"status": "failed", "error": f"{type(e).__name__}: {e}"[:300],
                "snapshot_id": cur["snapshot_id"] if cur else None}


def handler(event, context):  # Lambda entry point (EventBridge Scheduler)
    import boto3

    pub = Publisher(boto3.client("s3"), boto3.client("dynamodb"), os.environ["BUCKET"], os.environ["TABLE"])
    return run(pub, force=bool((event or {}).get("force")))
