"""Tests for sanitising, parsing and validating the real 17 Dec 2026 DUSIB page.

The fixture is the real page after sanitise(): contact popups, reporter names
and scripts removed. Expected numbers come from the page's own summary table.
"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from warmhandoff.ingest.parse import IST, ParseError, parse_report
from warmhandoff.ingest.sanitise import SanitiseError, find_phone_numbers, sanitise
from warmhandoff.ingest.validate import validate_report

FIXTURE = Path(__file__).parent / "fixtures" / "occupancy-2026-12-17.sanitised.html"
FETCHED = datetime(2026, 12, 17, 8, 30, tzinfo=timezone.utc)  # 14:00 IST


@pytest.fixture(scope="module")
def html() -> str:
    return FIXTURE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def report(html):
    return parse_report(html, FETCHED)


# ---------- sanitiser ----------

POPUP = (
    '<div id="sp7" style="display:none"><table><tr><th>Agency</th></tr>'
    "<tr><td>Some Caretaker</td><td>9812345678</td></tr></table>"
    '<div><a href="ns-detail.php?nsid=42" target="_blank">Detail</a></div></div>'
)


def test_sanitise_removes_popup_but_keeps_nsid():
    out = sanitise(f"<p>x</p>{POPUP}<p>y</p>")
    assert "Caretaker" not in out and "9812345678" not in out
    assert '<div id="sp7" data-nsid="42"></div>' in out


def test_sanitise_drops_reporter_name_keeps_time():
    out = sanitise('<span title="Reported by APX On 17/12/2026 At 11:14:43 am">13</span>')
    assert "APX" not in out
    assert "Reported On 17/12/2026 At 11:14:43 am" in out


def test_sanitise_refuses_leftover_phone_numbers():
    with pytest.raises(SanitiseError):
        sanitise("<p>call 9812345678</p>")


def test_sanitise_strips_scripts():
    assert "<script" not in sanitise("<script>track()</script><p>ok</p>")


def test_fixture_has_no_contacts(html):
    assert find_phone_numbers(html) == []
    assert "Reported by" not in html
    assert "<script" not in html.lower()


# ---------- parser ----------


def test_parses_every_shelter_with_ids(report):
    assert len(report.shelters) == 382
    assert len({s.code for s in report.shelters}) == 382
    assert all(s.nsid is not None for s in report.shelters)


def test_four_times_are_distinct(report):
    assert report.nights == tuple(date(2026, 12, d) for d in range(10, 17))
    assert report.page_generated_at == datetime(2026, 12, 17, 13, 36, 17, tzinfo=IST)
    assert report.fetched_at == FETCHED
    regharpura = next(s for s in report.shelters if s.code == "018")
    night = regharpura.night(date(2026, 12, 16))
    assert night.count == 13
    assert night.reported_at == datetime(2026, 12, 17, 11, 14, 43, tzinfo=IST)
    assert night.observed_night == date(2026, 12, 16)


def test_missing_report_is_none_not_zero(report):
    kabir = next(s for s in report.shelters if s.code == "191")
    assert all(o.count is None for o in kabir.observations if o.period == "night")
    assert all(o.reported_at is None for o in kabir.observations)


def test_headline_numbers_use_reporting_denominator(report):
    last = report.nights[-1]
    reporting = [s for s in report.shelters if s.night(last).count is not None]
    assert len(reporting) == 240
    assert sum(s.night(last).count for s in reporting) == 5831
    assert sum(s.capacity for s in reporting) == 15358
    assert round(5831 / 15358 * 100, 1) == 38.0


def test_type_assignment(report):
    by_type = {}
    for s in report.shelters:
        by_type[s.shelter_type] = by_type.get(s.shelter_type, 0) + 1
    assert by_type == {"rcc": 82, "porta_cabin": 98, "special_drive": 10, "temporary": 7, "tent": 172, "summer": 13}


def test_parse_rejects_naive_fetch_time(html):
    with pytest.raises(ParseError):
        parse_report(html, datetime(2026, 12, 17, 8, 30))


def test_parse_rejects_unrelated_page():
    with pytest.raises(ParseError):
        parse_report("<html><body>maintenance</body></html>", FETCHED)


# ---------- validator ----------


def test_real_page_validates(report, html):
    result = validate_report(report, html)
    assert result.ok, result.errors


def test_validator_catches_a_dropped_shelter(report):
    broken = dataclasses.replace(report, shelters=report.shelters[1:])
    assert not validate_report(broken).ok


def test_validator_catches_a_changed_count(report):
    s = report.shelters[0]
    obs = list(s.observations)
    obs[13] = dataclasses.replace(obs[13], count=(obs[13].count or 0) + 1)
    shelters = (dataclasses.replace(s, observations=tuple(obs)),) + report.shelters[1:]
    assert not validate_report(dataclasses.replace(report, shelters=shelters)).ok


def test_validator_catches_future_page(report):
    early = datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc)
    assert not validate_report(dataclasses.replace(report, fetched_at=early)).ok


def test_validator_catches_contact_leak(report):
    assert not validate_report(report, "<p>9812345678</p>").ok


# ---------- P0-G monotonic publication ----------

from warmhandoff.ingest.pipeline import publication_decision  # noqa: E402


def _meta(night="2026-12-16", frontier="2026-12-17T06:00:00+05:30", h="a", cells=None, nights=None):
    cells = cells if cells is not None else {("001", night): 10, ("002", night): 0}
    return {"last_night": night, "nights": nights or [night], "frontier": frontier, "semantic_hash": h,
            "cells": len(cells), "_cells": cells}


def test_publication_policy_is_monotonic():
    old = _meta()
    assert publication_decision(None, old, None)[0] == "publish"
    assert publication_decision(old, _meta(night="2026-12-15", nights=["2026-12-15"]), None)[0] == "reject"
    assert publication_decision(old, _meta(frontier="2026-12-17T05:00:00+05:30", h="b"), None)[0] == "reject"
    assert publication_decision(old, _meta(h="a"), old["_cells"]) == ("skip", "unchanged")
    # a correction: same frontier, one count changed
    fixed = _meta(h="b", cells={("001", "2026-12-16"): 11, ("002", "2026-12-16"): 0})
    assert publication_decision(old, fixed, old["_cells"])[0] == "publish"
    # a newer night is published even though old nights roll off the page
    assert publication_decision(old, _meta(night="2026-12-17", nights=["2026-12-17"], h="c",
                                           cells={("001", "2026-12-17"): 3}), old["_cells"])[0] == "publish"


def test_partial_page_is_rejected_and_zero_is_not_missing():
    old = _meta(cells={(f"{i:03d}", "2026-12-16"): 0 for i in range(100)})
    partial = _meta(h="b", cells={(f"{i:03d}", "2026-12-16"): 0 for i in range(90)})
    action, reason = publication_decision(old, partial, old["_cells"])
    assert action == "reject" and "10 of 100" in reason
    assert publication_decision(old, _meta(h="c", cells={(f"{i:03d}", "2026-12-16"): 0 for i in range(97)}),
                                old["_cells"])[0] == "publish"  # within tolerance


def test_new_frontier_does_not_hide_individual_timestamp_regression():
    old = _meta(cells={("001", "2026-12-16"): (10, "2026-12-17T06:00:00+05:30")})
    new = _meta(frontier="2026-12-17T07:00:00+05:30", h="b",
                cells={("001", "2026-12-16"): (9, "2026-12-17T05:00:00+05:30")})
    assert publication_decision(old, new, old["_cells"])[0] == "reject"


def test_semantic_hash_covers_metadata_and_night_values(report):
    from copy import deepcopy

    from warmhandoff.ingest.pipeline import build_snapshot, snapshot_meta

    original = build_snapshot(report, {}, "fixture", [])
    expected = snapshot_meta(original)["semantic_hash"]
    changes = {"name": "Corrected shelter name", "type": "tent", "capacity": 999, "labels": {"family": True},
               "lat": 28.6, "lng": 77.2, "coord_source": "geocoded"}
    for name, value in changes.items():
        revised = deepcopy(original)
        revised["shelters"][0][name] = value
        assert snapshot_meta(revised)["semantic_hash"] != expected
    for field, value in (("count", 999), ("reported_at", "2026-12-17T15:00:00+05:30")):
        revised = deepcopy(original)
        revised["shelters"][0]["nights"][0][field] = value
        assert snapshot_meta(revised)["semantic_hash"] != expected


def test_ingest_run_skips_unchanged_and_survives_a_lost_race(monkeypatch):
    import boto3
    from moto import mock_aws

    from warmhandoff.ingest import pipeline

    html = FIXTURE.read_text(encoding="utf-8")
    with mock_aws():
        s3, ddb = boto3.client("s3", region_name="ap-southeast-2"), boto3.client("dynamodb", region_name="ap-southeast-2")
        s3.create_bucket(Bucket="wh-ingest-test", CreateBucketConfiguration={"LocationConstraint": "ap-southeast-2"})
        ddb.create_table(TableName="t", BillingMode="PAY_PER_REQUEST",
                         AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
                         KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}])
        pub = pipeline.Publisher(s3, ddb, "wh-ingest-test", "t")
        t0 = datetime(2026, 12, 17, 8, 30, tzinfo=timezone.utc).timestamp()
        assert pipeline.run(pub, fetcher=lambda: html, now=t0)["status"] == "published"
        assert pipeline.run(pub, fetcher=lambda: html, now=t0 + 4 * 3600)["status"] == "unchanged"
        # a concurrent run moves CURRENT between this run's read and its publish
        real = pub.publish

        def racing(*a, **k):
            cur = pub.current()
            ddb.update_item(TableName="t", Key={"pk": {"S": "CURRENT"}, "sk": {"S": "SNAPSHOT"}},
                            UpdateExpression="SET version = :v", ExpressionAttributeValues={":v": {"N": str(cur["version"] + 1)}})
            return real(*a, **k)

        monkeypatch.setattr(pub, "publish", racing)
        monkeypatch.setattr(pipeline, "publication_decision", lambda *a: ("publish", "test"))
        assert pipeline.run(pub, fetcher=lambda: html, now=t0 + 8 * 3600)["status"] == "lost_race"
