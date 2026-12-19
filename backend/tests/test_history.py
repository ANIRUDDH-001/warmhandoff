from datetime import datetime
from pathlib import Path
import json

import pytest

from warmhandoff import api
from warmhandoff.domain.history import city_summary, snapshot_facts, window
from warmhandoff.domain.ranking import Tier, evidence


def archived_snapshot():
    path = Path(__file__).resolve().parents[1] / "eval/data/20261217T1809-9e6331.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_city_projection_preserves_population_without_mixing_denominators():
    snap = archived_snapshot()
    days = window(snap)
    summary = city_summary(snapshot_facts(snap, days), days)
    assert {key: summary[key] for key in (
        "shelters", "reporting", "occupied", "comparable_reporting", "comparable_occupied",
        "reporting_capacity", "occupied_without_capacity", "over_capacity"
    )} == {
        "shelters": 382, "reporting": 245, "occupied": 6165, "comparable_reporting": 244,
        "comparable_occupied": 5935, "reporting_capacity": 15888, "occupied_without_capacity": 230,
        "over_capacity": 19,
    }
    assert summary["comparable_occupied"] / summary["reporting_capacity"] == pytest.approx(0.37355, abs=0.0001)
    tents = next(t for t in summary["by_type"] if t["type"] == "tent")
    assert tents["occupied"] - tents["comparable_occupied"] == 230
    assert snap["summary"]["over_capacity_last_night"] == 20


@pytest.mark.parametrize("reported_at", [None, "malformed", "2026-12-18T16:00:00+05:30", "2026-12-16T06:00:00"])
def test_city_detail_and_ranking_keep_uncertain_count_distinct(monkeypatch, reported_at):
    snap = archived_snapshot()
    s = next(s for s in snap["shelters"] if s["code"] == "831")
    s["nights"] = [{"night": snap["last_night"], "count": 230, "reported_at": reported_at}]
    snap["shelters"] = [s]
    monkeypatch.setattr(api, "current_snapshot", lambda now: snap)
    monkeypatch.setattr(api, "ingest_status", lambda: None)
    now = datetime.fromisoformat("2026-12-19T16:00:00+05:30")
    city = api.city(now.timestamp())
    assert city["summary"]["uncertain_reporting"] == 1
    assert city["summary"]["reporting"] == 1
    assert city["summary"]["occupied"] == 230
    assert city["shelters"][0]["last_night_count"] == 230
    assert city["shelters"][0]["last_night_reported_at"] is None
    detail = api.shelter("831", now.timestamp())
    assert detail["last"]["count"] is None
    assert detail["shelter"]["nights"][-1] == {"night": snap["last_night"], "count": 230, "reported_at": None}
    facts = api._facts(s, datetime.fromisoformat(snap["fetched_at"]))
    assert evidence(facts, now.date(), now, 1).tier is Tier.C
