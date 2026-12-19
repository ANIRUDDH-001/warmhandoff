"""Snapshot publication integrity (F-03, D-51 as amended by D-76).

The denominator is every previously published cell with a count on a night both pages cover. Withdrawn
cells (count gone) and untimed cells (filing time gone) count towards the partial-page limit, which is
"more than 5%": exactly 5% is accepted. A withdrawn cell is published as missing (unknown, never zero) and
listed as provenance; a strict filing-time regression on a cell still present rejects the page.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

import boto3
import pytest

from test_api import env, publish  # noqa: F401  (env is the moto fixture)
from warmhandoff.domain.history import city_summary, snapshot_facts, window
from warmhandoff.ingest import pipeline
from warmhandoff.ingest.pipeline import publication_decision

NIGHT = "2026-12-16"


def meta(cells, frontier=None, night=NIGHT, h="new"):
    times = [v[1] for v in cells.values() if v[1]]
    return {"last_night": night, "nights": [night], "frontier": frontier or max(times, default=""),
            "semantic_hash": h, "cells": len(cells), "_cells": cells}


def timed(n, minute=0):
    """n timestamped cells for NIGHT, filed 06:00 + i minutes."""
    return {(f"{i:03d}", NIGHT): (i, f"2026-12-17T06:{(minute + i) % 60:02d}:00+05:30") for i in range(n)}


def decide(old_cells, new_cells):
    old = meta(old_cells, h="old")
    return publication_decision(old, meta(new_cells), old_cells)


@pytest.mark.parametrize("total,gone,expected", [
    (20, 1, "publish"),    # 1/20 = 5.00%: the limit is "more than 5%", so accepted
    (20, 2, "reject"),     # 2/20 = 10%
    (19, 1, "reject"),     # 1/19 = 5.26%
    (40, 2, "publish"),    # 2/40 = 5.00%
    (41, 2, "publish"),    # 4.88%
    (39, 2, "reject"),     # 5.13%
    (1738, 1, "publish"),  # the audited live case: one of 1,738 timestamped cells
    (1738, 86, "publish"), # 4.95%
    (1738, 87, "reject"),  # 5.006%
])
def test_threshold_boundaries_on_the_real_denominator(total, gone, expected):
    old = timed(total)
    new = {k: v for i, (k, v) in enumerate(sorted(old.items())) if i >= gone}  # drop the earliest-filed cells
    action, reason = decide(old, new)
    assert action == expected, reason
    if expected == "publish":
        assert reason == f"correction: {gone} of {total} reported cells withdrawn or untimed"


def test_withdrawing_the_newest_filing_is_not_an_older_page():
    """Before the fix the frontier rule rejected first: the withdrawn cell held the newest report time."""
    old = timed(100)
    newest = max(old, key=lambda k: old[k][1])
    new = {k: v for k, v in old.items() if k != newest}
    assert decide(old, new)[0] == "publish"


def test_an_older_page_is_still_rejected():
    old = timed(100)
    stale = {k: (c, t.replace("06:", "05:")) for k, (c, t) in old.items()}  # every filing an hour earlier
    action, reason = decide(old, stale)
    assert action == "reject" and "older" in reason


def test_a_single_filing_time_regression_rejects():
    old = timed(100)
    key = sorted(old)[50]
    new = dict(old)
    new[key] = (old[key][0], "2026-12-17T05:00:00+05:30")
    action, reason = decide(old, new)
    assert action == "reject" and reason == "older report timestamp for 1 overlapping shelter-night(s)"


def test_untimed_cells_count_towards_the_limit():
    old = timed(20)
    keys = sorted(old)
    one = {**old, keys[3]: (old[keys[3]][0], None)}
    assert decide(old, one)[0] == "publish"
    two = {k: v for k, v in one.items() if k != keys[4]}  # one untimed + one withdrawn = 2/20
    assert decide(old, two)[0] == "reject"
    assert pipeline.cell_changes(old, meta(two)) == {"overlap": 20, "withdrawn": [keys[4]], "untimed": [keys[3]],
                                            "regressed": []}


def test_denominator_is_only_nights_both_pages_cover():
    old = {**timed(20), **{(f"{i:03d}", "2026-12-15"): (1, "2026-12-16T06:00:00+05:30") for i in range(50)}}
    new = {k: v for k, v in timed(20).items() if k != ("000", NIGHT)}
    new_meta = meta(new)  # nights == [16 Dec]: the 15 Dec column rolled off and is not "missing"
    assert pipeline.cell_changes(old, new_meta)["overlap"] == 20
    assert publication_decision(meta(old, h="old"), new_meta, old)[0] == "publish"


def test_partial_page_rejection_counts_untimed_previous_cells_too():
    """Cells that never had a filing time are still previously reported cells (denominator and loss)."""
    old = {(f"{i:03d}", NIGHT): (0, None) for i in range(100)}
    new = {k: v for k, v in old.items() if int(k[0]) >= 6}
    old_meta = meta(old, frontier="2026-12-17T06:00:00+05:30", h="old")
    action, reason = publication_decision(old_meta, meta(new, frontier="2026-12-17T06:00:00+05:30"), old)
    assert action == "reject" and "6 of 100" in reason


@pytest.fixture
def withdraw(monkeypatch):
    """Make the next fetched page withdraw one timestamped cell, as DUSIB would: the cell becomes empty and the
    page's own totals follow (summary recomputed the way build_snapshot computes it)."""
    real = pipeline.build_snapshot
    chosen = {}

    def build(report, coords, sid, warnings):
        snap = real(report, coords, sid, warnings)
        if chosen.get("on"):
            row = next(s for s in snap["shelters"] if s["nights"][-1]["reported_at"])
            chosen["code"], chosen["count"] = row["code"], row["nights"][-1]["count"]
            row["nights"][-1].update(count=None, reported_at=None)
            days = window(snap)
            snap["summary"] = city_summary(snapshot_facts(snap, days), days)
        return snap

    monkeypatch.setattr(pipeline, "build_snapshot", build)
    return chosen


def stored(sid):
    return json.loads(boto3.client("s3").get_object(Bucket="wh-test-bucket", Key=f"snapshots/{sid}.json")["Body"].read())


def test_one_withdrawn_cell_publishes_as_unknown_with_provenance(env, withdraw, caplog):  # noqa: F811
    first = publish()
    assert first["status"] == "published"
    before = stored(first["snapshot_id"])
    withdraw["on"] = True
    caplog.set_level(logging.INFO, logger="warmhandoff.ingest.pipeline")
    later = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc).timestamp()
    r = publish(now=later)
    assert r["status"] == "published" and r["reason"].startswith("correction: 1 of "), r
    after = stored(r["snapshot_id"])
    cell = next(s for s in after["shelters"] if s["code"] == withdraw["code"])["nights"][-1]
    assert cell == {"night": NIGHT, "count": None, "reported_at": None}  # missing, not zero, not carried forward
    assert after["withdrawn_since_previous"] == {"previous": first["snapshot_id"],
                                                 "cells": [[withdraw["code"], NIGHT]]}
    # Totals treat it as unknown: one fewer reporting shelter, its count leaves the occupied total.
    assert after["summary"]["reporting"] == before["summary"]["reporting"] - 1
    assert after["summary"]["occupied"] == before["summary"]["occupied"] - withdraw["count"]
    # The API serves the new snapshot (the pointer moved) and the decision is logged with counts only.
    code, city = __import__("test_api").call(env, "GET", "/city")
    assert code == 200 and city["snapshot_id"] == r["snapshot_id"]
    lines = [json.loads(m.getMessage()) for m in caplog.records if m.name == "warmhandoff.ingest.pipeline"]
    entry = [x for x in lines if x["action"] == "publish"][-1]
    assert entry["withdrawn"] == 1 and entry["untimed"] == 0 and entry["regressed"] == 0
    assert entry["current"] == first["snapshot_id"] and entry["candidate"] == r["snapshot_id"]
    shared = sum(n["count"] is not None and n["night"] in after["nights"] for s in before["shelters"] for n in s["nights"])
    assert entry["overlap"] == shared and entry["cells"] == shared - 1  # same page otherwise
    text = json.dumps(lines)
    assert withdraw["code"] not in text and "<" not in text  # no shelter identity or markup in the log


def test_every_ingest_outcome_logs_one_decision(env, caplog):  # noqa: F811
    caplog.set_level(logging.INFO, logger="warmhandoff.ingest.pipeline")
    t0 = datetime(2026, 12, 17, 8, 30, tzinfo=timezone.utc).timestamp()
    outcomes = [publish(now=t0)["status"], publish(now=t0 + 60)["status"],
                publish(now=t0 + 4 * 3600)["status"],
                publish(now=t0 + 8 * 3600, html="<html>maintenance</html>")["status"]]
    assert outcomes == ["published", "skipped", "unchanged", "failed"]
    actions = [json.loads(m.getMessage())["action"] for m in caplog.records
               if m.name == "warmhandoff.ingest.pipeline"]
    assert actions == ["publish", "skip", "skip", "failed"]
    failed = json.loads(caplog.records[-1].getMessage())
    assert failed["reason"].startswith("parse: ") and caplog.records[-1].levelno == logging.WARNING


def test_ingest_logger_emits_info_without_the_api_module():
    """The ingest Lambda never imports api.py, which sets the root logger to INFO; this test module imports it
    (through test_api), so check the pipeline logger's own level rather than the effective one."""
    assert pipeline.log.level == logging.INFO


def tags(key):
    r = boto3.client("s3").get_object_tagging(Bucket="wh-test-bucket", Key=key)
    return {t["Key"]: t["Value"] for t in r["TagSet"]}


def test_only_superseded_snapshots_are_tagged_for_expiry(env, withdraw):  # noqa: F811
    """F-06: the lifecycle rule expires only objects tagged superseded, so the served snapshot never ages out."""
    first = publish()["snapshot_id"]
    assert tags(f"snapshots/{first}.json") == {}
    withdraw["on"] = True
    second = publish(now=datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc).timestamp())["snapshot_id"]
    assert second != first
    for key in (f"snapshots/{first}.json", f"sanitised/{first}.html.gz"):
        assert tags(key) == {"state": "superseded"}
    for key in (f"snapshots/{second}.json", f"sanitised/{second}.html.gz"):
        assert tags(key) == {}
    # Rejected, unchanged and failed runs never tag the snapshot still being served.
    publish(now=datetime(2026, 12, 17, 18, 0, tzinfo=timezone.utc).timestamp(), html="<html>down</html>")
    assert tags(f"snapshots/{second}.json") == {}


def test_a_tagging_failure_never_fails_the_publish(env, withdraw, caplog):  # noqa: F811
    first = publish()["snapshot_id"]
    withdraw["on"] = True
    s3 = boto3.client("s3")

    class Denied:
        def __getattr__(self, name):
            return getattr(s3, name)

        def put_object_tagging(self, **kw):
            raise RuntimeError("AccessDenied")

    pub = pipeline.Publisher(Denied(), boto3.client("dynamodb"), "wh-test-bucket", "t")
    from test_api import FIXTURE

    caplog.set_level(logging.WARNING, logger="warmhandoff.ingest.pipeline")
    r = pipeline.run(pub, fetcher=lambda: FIXTURE.read_text(encoding="utf-8"),
                     now=datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc).timestamp())
    assert r["status"] == "published" and r["snapshot_id"] != first
    assert tags(f"snapshots/{first}.json") == {}  # kept (never deleted), not expired
    assert any("retire_failed" in m.getMessage() for m in caplog.records)


def test_lifecycle_expires_only_tagged_objects():
    import re
    from pathlib import Path

    text = (Path(__file__).parents[1] / "template.yaml").read_text(encoding="utf-8")
    rules = text[text.index("LifecycleConfiguration:"):text.index("OwnershipControls:")]
    assert "TagFilters: [{ Key: state, Value: superseded }]" in rules
    assert len(re.findall(r"ExpirationInDays", rules)) == 1  # no unscoped expiry rule remains
