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

from ..domain.history import city_summary, snapshot_facts
from ..domain.suitability import labels_from_name
from .parse import IST, Report, parse_report
from .sanitise import sanitise
from .validate import timestamp_plausible, validate_report

log = logging.getLogger(__name__)
log.setLevel(logging.INFO)  # the ingest Lambda never imports api.py, which is what sets the root to INFO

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

    snapshot = {
        "snapshot_id": snapshot_id,
        "source": SOURCE_URL,
        "page_generated_at": report.page_generated_at.isoformat(),
        "fetched_at": report.fetched_at.isoformat(),
        "nights": [d.isoformat() for d in report.nights],
        "last_night": last.isoformat(),
        "warnings": warnings[:50],
        "shelters": shelters,
    }
    days = tuple(report.nights)
    snapshot["summary"] = city_summary(snapshot_facts(snapshot, days), days)
    return snapshot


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


def _filed(cell) -> str | None:
    return cell[1] if isinstance(cell, tuple) else None


def cell_changes(old_cells: dict, new: dict) -> dict:
    """How the previously published cells fare on the new page, over the nights both pages cover (D-76).

    * ``overlap``   previously reported cells (count present) on shared nights: the denominator;
    * ``withdrawn`` cells whose count is gone: DUSIB removed or retracted it, or the page is partial;
    * ``untimed``   cells that had a usable filing time and now have none (evidence ignores them);
    * ``regressed`` cells whose filing time moved backwards (an older or mixed page, never a correction)."""
    overlap = [k for k in old_cells if k[1] in new["nights"]]
    withdrawn, untimed, regressed = [], [], []
    for key in overlap:
        before, after = _filed(old_cells[key]), new["_cells"].get(key)
        if after is None:
            withdrawn.append(key)
        elif before and not _filed(after):
            untimed.append(key)
        elif before and datetime.fromisoformat(_filed(after)) < datetime.fromisoformat(before):
            regressed.append(key)
    return {"overlap": len(overlap), "withdrawn": sorted(withdrawn), "untimed": sorted(untimed),
            "regressed": sorted(regressed)}


def publication_decision(old: dict | None, new: dict, old_cells: dict | None) -> tuple[str, str]:
    """('publish' | 'skip' | 'reject', reason). Monotonic: never replaces newer evidence with older evidence.

    * an older observed night                                                -> reject (stale page or cache)
    * an older newest filing on the same night, among cells still on the page -> reject (stale page or cache)
    * any overlapping cell whose filing time moved backwards                 -> reject (older or mixed page)
    * identical counts, capacities and report times                          -> skip (nothing new)
    * withdrawn + untimed cells > 5% of previously reported cells on shared
      nights                                                                 -> reject (partial page)
    * otherwise, including a few withdrawn cells                             -> publish (DUSIB correction)
    A withdrawn cell is published as DUSIB now shows it: missing, hence unknown, never zero, and never carried
    forward as if still reported (D-76). Exactly 5% is accepted; the limit is "more than 5%"."""
    if not old or "last_night" not in old:
        return "publish", "first snapshot with publication metadata"
    if new["last_night"] < old["last_night"]:
        return "reject", f"older night {new['last_night']} < {old['last_night']}"
    old_frontier = old.get("frontier", "")
    if old_cells:  # a withdrawn cell must not make the remaining page look older than it is
        kept = [_filed(v) for k, v in old_cells.items() if _filed(v) and _filed(new["_cells"].get(k))]
        old_frontier = max(kept, default="")
    if new["last_night"] == old["last_night"] and new["frontier"] < old_frontier:
        return "reject", "older newest report on the same night"
    if new["semantic_hash"] == old.get("semantic_hash"):
        return "skip", "unchanged"
    if old_cells:
        c = cell_changes(old_cells, new)
        if c["regressed"]:
            return "reject", f"older report timestamp for {len(c['regressed'])} overlapping shelter-night(s)"
        lost = len(c["withdrawn"]) + len(c["untimed"])
        if c["overlap"] and lost / c["overlap"] > MAX_CELL_REGRESSION:
            return "reject", f"partial report: {lost} of {c['overlap']} reported cells missing or untimed"
        if lost:
            return "publish", f"correction: {lost} of {c['overlap']} reported cells withdrawn or untimed"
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

    def retire(self, sid: str) -> bool:
        """Mark a snapshot that is no longer served as superseded (F-06). The bucket lifecycle expires only
        objects carrying this tag, so the snapshot CURRENT points to is never aged out, however long ingest
        is rejected or down. Best effort: a failure leaves the object kept, never deleted."""
        tags = {"TagSet": [{"Key": "state", "Value": "superseded"}]}
        try:
            for key in (f"snapshots/{sid}.json", f"sanitised/{sid}.html.gz"):
                self.s3.put_object_tagging(Bucket=self.bucket, Key=key, Tagging=tags)
            return True
        except Exception as e:  # noqa: BLE001 - retention is housekeeping; it must never fail a publish
            log.warning(json.dumps({"event": "retire_failed", "snapshot": sid, "error": type(e).__name__}))
            return False


def decision_log(action: str, reason: str, now: float, **fields) -> dict:
    """One structured line per ingest run (D-76). Counts, identifiers and times only: never page text,
    shelter names or contact details."""
    entry = {"event": "ingest_decision", "action": action, "reason": reason[:200],
             "ms": int((time.time() - now) * 1000), **{k: v for k, v in fields.items() if v is not None}}
    (log.warning if action in ("reject", "failed") else log.info)(json.dumps(entry, sort_keys=True))
    return entry


def run(publisher: Publisher, fetcher=fetch, now: float | None = None, force: bool = False) -> dict:
    now = now or time.time()
    cur = publisher.current()
    current_id = cur["snapshot_id"] if cur else None
    if cur and not force and now - cur["fetched_at"] < MIN_FETCH_INTERVAL:
        decision_log("skip", "fetched recently", now, current=current_id)
        return {"status": "skipped", "reason": "fetched recently", "snapshot_id": current_id}
    stage, facts = "fetch", {}
    try:
        raw = fetcher()
        stage = "sanitise"
        clean = sanitise(raw)
        del raw  # the contact-bearing page never leaves this function
        stage = "parse"
        fetched_at = datetime.fromtimestamp(now, timezone.utc)
        report = parse_report(clean, fetched_at)
        stage = "validate"
        result = validate_report(report, clean)
        if not result.ok:
            raise ValueError("validation failed: " + "; ".join(result.errors[:5]))
        stage = "decide"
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
        changes = cell_changes(old_cells, meta) if old_cells else None
        facts = {"current": current_id, "candidate": sid, "last_night": meta["last_night"],
                 "frontier": meta["frontier"], "cells": meta["cells"], "warnings": len(result.warnings),
                 **({"overlap": changes["overlap"], "withdrawn": len(changes["withdrawn"]),
                     "untimed": len(changes["untimed"]), "regressed": len(changes["regressed"])} if changes else {})}
        if action != "publish" and not (force and action == "skip"):
            decision_log(action, reason, now, **facts)
            publisher.record_attempt(action == "skip", f"{action}: {reason}", now)
            return {"status": "unchanged" if action == "skip" else "rejected", "reason": reason,
                    "snapshot_id": current_id}
        if changes and (changes["withdrawn"] or changes["untimed"]):
            # Provenance: which previously reported cells this page no longer reports. They are published as
            # missing (unknown), exactly as DUSIB now shows them; nothing is carried forward (D-76).
            snap["withdrawn_since_previous"] = {"previous": current_id,
                                                "cells": [list(k) for k in changes["withdrawn"] + changes["untimed"]]}
        stage = "publish"
        try:
            publisher.publish(snap, clean, digest, now, expected=cur, meta=meta)
        except publisher.ddb.exceptions.ConditionalCheckFailedException:
            decision_log("lost_race", "another run published first", now, **facts)
            publisher.record_attempt(True, "lost race: another run published first", now)
            winner = (publisher.current() or {}).get("snapshot_id")
            if winner != sid:  # an identical winner shares our object keys and must stay untagged
                publisher.retire(sid)
            return {"status": "lost_race", "snapshot_id": winner}
        if current_id and current_id != sid:
            publisher.retire(current_id)
        decision_log("publish", reason, now, **facts)
        publisher.record_attempt(True, f"published {sid} ({reason})", now)
        return {"status": "published", "snapshot_id": sid, "warnings": len(result.warnings), "reason": reason}
    except Exception as e:  # keep last-known-good; record why
        message = f"{type(e).__name__}: {e}"[:300]
        decision_log("failed", f"{stage}: {type(e).__name__}", now, error=message, **(facts or {"current": current_id}))
        publisher.record_attempt(False, message, now)
        return {"status": "failed", "error": message, "snapshot_id": current_id}


def handler(event, context):  # Lambda entry point (EventBridge Scheduler)
    import boto3

    pub = Publisher(boto3.client("s3"), boto3.client("dynamodb"), os.environ["BUCKET"], os.environ["TABLE"])
    return run(pub, force=bool((event or {}).get("force")))
