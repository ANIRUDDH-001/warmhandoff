import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest
import test_api
from allocation_eval import cases, make, oracle
from test_api import _session, call

from warmhandoff.domain.allocation import Candidate, Group, feasible_matrix, greedy, order_sensitivity, solve
from warmhandoff.domain.ranking import ShelterFacts
from warmhandoff.domain.suitability import Category, Person, Verdict

ARCHIVE = Path(__file__).resolve().parents[1] / "eval/data/20261217T1809-9e6331.json"
PATH = "/allocation/explore"
PICKUP = (28.6676, 77.2283)
aws_env = test_api.env


@pytest.fixture
def published(aws_env, monkeypatch):
    snap = json.loads(ARCHIVE.read_bytes())
    monkeypatch.setattr(aws_env, "current_snapshot", lambda now: snap)
    return aws_env, snap


def scenario(*, wheelchair=False):
    woman = {"category": "woman", "needs": {"wheelchair": "no", "deaddiction": "no", "unwell": "no"}}
    person = deepcopy(woman)
    if wheelchair:
        person["needs"]["wheelchair"] = "yes"
    return {"mode": "assess", "groups": [
        {"id": "g1", "landmark": "kashmere", "people": [person, deepcopy(woman)]},
        {"id": "g2", "landmark": "kashmere", "people": [deepcopy(woman) for _ in range(3)]},
    ], "candidates": [{"code": "191", "places": 3}, {"code": "202", "places": 2}]}


def run(api, token, request):
    response = api.handler({"rawPath": PATH, "requestContext": {"http": {"method": "POST"}, "requestId": "local"},
                            "headers": {"authorization": f"Bearer {token}"}, "body": json.dumps(request)}, None)
    assert response["headers"]["cache-control"] == "private, no-store"
    assert response["headers"]["x-request-id"] == "local"
    payload = json.loads(response["body"])
    if response["statusCode"] >= 400:
        assert payload["error"]["request_id"] == "local"
    return response["statusCode"], payload


def calculation(request, assessment, confirmations=()):
    return {**request, "mode": "calculate", "objective": "groups",
            "snapshot_id": assessment["snapshot"]["snapshot_id"], "confirmations": list(confirmations)}


def test_scenario_uses_real_distances_simulated_places_only_and_no_operational_writes(published, monkeypatch):
    api, snap = published
    token = _session(api)
    request = scenario()
    monkeypatch.setattr(api, "router", lambda: pytest.fail("Allocation called routing"))
    monkeypatch.setattr(api, "schedule_expiry", lambda *a: pytest.fail("Allocation scheduled expiry"))
    status, preview = run(api, token, request)
    assert status == 200 and preview["snapshot"]["snapshot_id"] == snap["snapshot_id"]
    status, result = run(api, token, calculation(request, preview))
    assert status == 200 and result["simulation"]
    assert result["greedy"]["groups"] == 1 and result["exact"]["groups"]["groups"] == 2
    assert [r["code"] for r in result["exact"]["groups"]["assignments"]] == ["202", "191"]
    assert result["exact"]["groups"]["assignments"][0]["reason"] == "nearer_capacity_used"
    assert result["greedy"]["assignments"][1]["reason"] == "capacity_used"
    assert [r["groups"] for r in result["order_sensitivity"]] == [1, 2]
    assert result["candidates"][0]["simulated_places"] == 3
    keys = api.client("dynamodb").scan(TableName="t")["Items"]
    assert all(row["pk"]["S"].startswith(("QUOTA#allocation#", "QUOTA#sessions#")) for row in keys)
    assert api.client("s3").list_objects_v2(Bucket="wh-test-bucket")["KeyCount"] == 0


def test_confirmation_is_pair_and_revision_bound(published):
    api, snap = published
    token = _session(api)
    request = scenario(wheelchair=True)
    _, preview = run(api, token, request)
    first, second, third, _ = preview["matrix"]
    assert first["blocks"] == second["blocks"] == ["needs_confirmation"]
    assert first["confirmation"] != second["confirmation"] and third["confirmation"] is None
    _, result = run(api, token, calculation(request, preview, [second["confirmation"]]))
    assert [edge["simulated_confirmation"] for edge in result["matrix"]] == [False, True, False, False]
    assert result["greedy"]["groups"] == 2
    latest = calculation(request, preview, [second["confirmation"]])
    latest["groups"][0]["landmark"] = "jama-masjid"
    assert run(api, token, latest)[1]["error"]["code"] == "stale_confirmation"
    snap["snapshot_id"] = "new-publication"
    assert run(api, token, latest)[1]["error"]["code"] == "snapshot_changed"


@pytest.mark.parametrize(("field", "value"), [
    ("groups", []), ("groups", scenario()["groups"] * 3), ("groups", [scenario()["groups"][0]] * 2),
    ("groups", [{"id": "g1", "landmark": {"lat": 20, "lng": 44}, "people": [{}]}, scenario()["groups"][1]]),
    ("groups", [{"id": "g1", "landmark": "aiims", "people": []}, scenario()["groups"][1]]),
    ("candidates", []), ("candidates", scenario()["candidates"] * 5),
    ("candidates", [{"code": "191", "places": True}]), ("candidates", [{"code": "191", "places": 3.0}]),
    ("candidates", [{"code": "191", "places": 501}]), ("candidates", [{"code": "missing!", "places": 0}]),
    ("candidates", [{"code": "000000", "places": 0}]), ("candidates", [scenario()["candidates"][0]] * 2),
    ("note", "extra field"),
])
def test_strict_inputs(published, field, value):
    api, _ = published
    assert run(api, _session(api), {**scenario(), field: value})[0] == 400


def test_access_and_separate_quota(published):
    api, _ = published
    token = _session(api)
    _, caretaker = call(api, "POST", "/sessions/caretaker", token=token)
    assert run(api, caretaker["token"], scenario())[0] == 401
    assert run(api, "", scenario())[0] == 401
    ws = api.auth.verify(token, "volunteer").workspace
    now = 1800000000
    for _ in range(10):
        api.dispatch("allocation", {}, {"authorization": f"Bearer {token}"}, scenario(), now)
    with pytest.raises(api.ApiError, match="Too many requests"):
        api.dispatch("allocation", {}, {"authorization": f"Bearer {token}"}, scenario(), now)
    api.take_quota("options", now, ws)


def test_duplicate_json_fields_return_structured_errors(published):
    api, _ = published
    response = api.handler({"rawPath": PATH, "requestContext": {"http": {"method": "POST"}, "requestId": "local"},
                            "body": '{"mode":"assess","mode":"calculate"}'}, None)
    assert response["statusCode"] == 400
    assert json.loads(response["body"])["error"]["code"] == "invalid_json"


def test_undecided_access_need_requires_confirmation_even_with_compatible_label(published):
    api, _ = published
    token = _session(api)
    request = scenario()
    for person in request["groups"][0]["people"]:
        person["needs"]["wheelchair"] = "unknown"
    _, output = run(api, token, request)
    assert output["matrix"][0]["blocks"] == ["needs_confirmation"]
    assert output["matrix"][2]["blocks"] == []


def test_blocks_and_suitability_safeguards():
    women = ShelterFacts("1", "Hall (Women) (Handicapped)", "hall", 50, *PICKUP, ())
    candidates = (Candidate(women, 1), Candidate(replace(women, code="2", lat=None), 6),
                  Candidate(replace(women, code="3", lat=28.39), 6),
                  Candidate(replace(women, code="4", name="Drug addicts (Men)"), 6))
    groups = (Group("g1", (Person(Category.WOMAN, wheelchair=True), Person(Category.WOMAN)), PICKUP),
              Group("g2", (Person(Category.MAN),), PICKUP))
    first, second = feasible_matrix(groups, candidates, frozenset({("g2", "1"), ("g1", "4")}))
    assert first[0].blocks == ("needs_confirmation", "insufficient_capacity")
    assert first[0].suitability.verdict is Verdict.UNKNOWN
    assert first[1].blocks == ("needs_confirmation", "missing_coordinates")
    assert first[2].blocks == ("needs_confirmation", "outside_radius")
    assert first[3].blocks == second[0].blocks == second[3].blocks == ("incompatible",)
    assert any(check.reason == "De-addiction shelter only" for check in second[3].suitability.checks)


@pytest.mark.parametrize("problem", list(cases(count=25)))
def test_exact_against_independent_oracle(problem):
    for mode in ("groups", "people"):
        assert solve(problem, mode).assignments == oracle(problem, mode)


def test_stable_ids_and_objective_trade_off():
    tied = make([1, 1], [1], [[42], [42]])
    assert solve(tied).assignments == (0, None)
    assert solve(replace(tied, ids=("g2", "g1"))).assignments == (None, 0)
    trade = make([1, 1, 3], [3], [[1], [1], [1]])
    assert solve(trade, "groups").assignments == (0, 0, None)
    assert solve(trade, "people").assignments == (None, None, 0)
    assert greedy(trade, (2, 0, 1)).assignments == (None, None, 0)
    assert sum(o["orders"] for o in order_sensitivity(trade)) == 6
