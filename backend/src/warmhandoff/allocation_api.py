"""Request validation and public representation for the simulation route."""

import re
from dataclasses import asdict

from . import api
from .api import MAX_PEOPLE, NEEDS, TRI, ApiError, _int, _meta, group_of, parse_intake
from .domain.allocation import (
    MAX_CANDIDATES,
    MAX_GROUPS,
    OBJECTIVES,
    Candidate,
    Group,
    Plan,
    Problem,
    feasible_matrix,
    greedy,
    order_sensitivity,
    solve,
)
from .domain.history import last_report, night_json, snapshot_facts, window
from .domain.insights import LANDMARKS
from .domain.ranking import MAX_STRAIGHT_M
from .referrals import MAX_PLACES, request_hash

PICKUPS = {key: coords for key, _, coords in LANDMARKS}


def _fields(value, required: set[str]) -> None:
    if not isinstance(value, dict) or value.keys() != required:
        raise ApiError(400, "invalid_schema", "Expected fields: " + ", ".join(sorted(required)) + ".")


def _matches(value, pattern: str) -> bool:
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _items(value, low: int, high: int, label: str) -> list:
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise ApiError(400, "invalid_count", f"Expected {low} to {high} {label}.")
    return value


def strict_object(items: list[tuple]) -> dict:
    obj = dict(items)
    if len(obj) != len(items):
        raise ApiError(400, "invalid_json", "JSON object keys must be unique.")
    return obj


def _group(row: dict) -> Group:
    _fields(row, {"id", "landmark", "people"})
    if not _matches(row["id"], r"g[1-9][0-9]{0,5}"):
        raise ApiError(400, "invalid_group", "Group identifiers must be g followed by 1 to 6 digits.")
    landmark = row["landmark"]
    if not isinstance(landmark, str) or landmark not in PICKUPS:
        raise ApiError(400, "invalid_pickup", "Choose a curated Delhi pickup landmark.")
    people = _items(row["people"], 1, MAX_PEOPLE, "people per group")
    for person in people:
        _fields(person, {"category", "needs"})
        _fields(person["needs"], set(NEEDS))
        if not isinstance(person["category"], str) or any(v not in TRI for v in person["needs"].values()):
            raise ApiError(400, "invalid_person", "Choose a supported composition and need value for each person.")
    pickup = PICKUPS[landmark]
    intake = parse_intake({"people": people, "pickup": dict(zip(("lat", "lng"), pickup))})
    undecided = tuple(label for key, label in (("wheelchair", "Need for step-free access"),
                                              ("deaddiction", "Need for de-addiction support"))
                      if any(person["needs"][key] == "unknown" for person in people))
    return Group(row["id"], tuple(group_of(intake)), pickup, undecided)


def _selection(row: dict) -> tuple[str, int]:
    _fields(row, {"code", "places"})
    if not _matches(row["code"], r"[0-9A-Za-z]{1,6}"):
        raise ApiError(400, "invalid_shelter", "Choose a valid published shelter code.")
    places = row["places"]
    if not _int(places) or not 0 <= places <= MAX_PLACES:
        raise ApiError(400, "invalid_places", f"Simulated places must be a whole number from 0 to {MAX_PLACES}.")
    return row["code"], places


def _unique(values) -> None:
    values = tuple(values)
    if len(set(values)) != len(values):
        raise ApiError(400, "duplicate", "Groups, candidates and confirmations must each be unique.")


def _history(candidate: Candidate) -> dict:
    facts = candidate.facts
    return {"code": facts.code, "name": facts.name[:250], "type": facts.shelter_type,
            "listed_capacity": facts.capacity, "simulated_places": candidate.places,
            "latest_observation": night_json(facts.nights[-1]) if facts.nights else None,
            "last_validated_report": last_report(facts)}


def _plan(problem: Problem, edges: tuple, plan: Plan) -> dict:
    assignments = []
    for i, j in enumerate(plan.assignments):
        row = edges[i]
        if j is None:
            blocks = sorted({block for edge in row for block in edge.blocks})
            reason = "capacity_used" if any(not edge.blocks for edge in row) else "no_eligible_shelter"
            detail = {"code": None, "distance_m": None, "reason": reason, "blocks": blocks}
        else:
            nearer_full = [problem.codes[k] for k, edge in enumerate(row)
                           if not edge.blocks and edge.distance < row[j].distance
                           and plan.remaining[k] < problem.sizes[i]]
            detail = {"code": problem.codes[j], "distance_m": round(row[j].distance, 3),
                      "reason": "nearer_capacity_used" if nearer_full else "feasible_assignment",
                      "nearer_full": nearer_full}
        assignments.append({"group_id": problem.ids[i], "people": problem.sizes[i], **detail})
    return {
        "groups": plan.groups, "people": plan.people, "distance_m": round(plan.distance, 3),
        "unallocated_groups": len(problem.ids) - plan.groups,
        "unallocated_people": sum(problem.sizes) - plan.people,
        "remaining": dict(zip(problem.codes, plan.remaining)),
        "assignments": assignments,
    }


def explore(workspace: str, body: dict, now: float) -> dict:
    mode = body.get("mode")
    if mode not in ("assess", "calculate"):
        raise ApiError(400, "invalid_mode", "Choose assess or calculate.")
    fields = {"mode", "groups", "candidates"}
    if mode == "calculate":
        fields |= {"objective", "snapshot_id", "confirmations"}
    _fields(body, fields)
    groups = tuple(_group(row) for row in _items(body["groups"], 2, MAX_GROUPS, "groups"))
    selections = [_selection(row) for row in _items(body["candidates"], 1, MAX_CANDIDATES, "candidates")]
    _unique(group.id for group in groups)
    _unique(code for code, _ in selections)
    objective = body.get("objective")
    tokens = body.get("confirmations", [])
    if mode == "calculate":
        if objective not in OBJECTIVES:
            raise ApiError(400, "invalid_objective", "Choose groups or people.")
        if not _matches(body["snapshot_id"], r"[0-9A-Za-z_-]{1,80}"):
            raise ApiError(400, "invalid_snapshot", "Supply the assessed snapshot identifier.")
        if not all(_matches(token, r"[0-9a-f]{64}") for token in
                   _items(tokens, 0, MAX_GROUPS * MAX_CANDIDATES, "confirmations")):
            raise ApiError(400, "invalid_confirmation", "Use only confirmation references from assessment.")
        _unique(tokens)
    snap = api.current_snapshot(now)
    if mode == "calculate" and body["snapshot_id"] != snap["snapshot_id"]:
        raise ApiError(409, "snapshot_changed", "A new shelter report is available. Review feasibility again.")
    selected = dict(selections)
    rows = [row for row in snap["shelters"] if row["code"] in selected]
    facts = {s.code: s for s in snapshot_facts({**snap, "shelters": rows}, window(snap))}
    if facts.keys() != selected.keys():
        raise ApiError(400, "invalid_shelter", "A selected shelter is absent from the published report.")
    candidates = tuple(Candidate(facts[code], places) for code, places in selections)
    initial = feasible_matrix(groups, candidates)
    offered = {}
    for i, row in enumerate(initial):
        for j, edge in enumerate(row):
            if edge.can_confirm:
                # An acknowledgement reference, bound to the raw declared needs and pair inputs.
                token = request_hash({
                    "version": 1, "workspace": workspace, "snapshot": snap["snapshot_id"],
                    "group": body["groups"][i], "candidate": body["candidates"][j],
                })
                offered[token] = (groups[i].id, candidates[j].facts.code)
    if set(tokens) - offered.keys():
        raise ApiError(409, "stale_confirmation", "A simulation confirmation changed. Review feasibility again.")
    confirmed = frozenset(offered[token] for token in tokens)
    references = {pair: token for token, pair in offered.items()}
    edges = feasible_matrix(groups, candidates, confirmed) if confirmed else initial
    matrix = []
    for group, row in zip(groups, edges):
        for candidate, edge in zip(candidates, row):
            pair = (group.id, candidate.facts.code)
            matrix.append({"group_id": pair[0], "code": pair[1], "verdict": edge.suitability.verdict,
                           "checks": [asdict(check) for check in edge.suitability.checks],
                           "distance_m": None if edge.distance is None else round(edge.distance, 3),
                           "blocks": edge.blocks, "confirmation": references.get(pair),
                           "simulated_confirmation": pair in confirmed})
    result = {"schema_version": 1, "simulation": True, "mode": mode, "snapshot": _meta(snap),
              "radius_m": MAX_STRAIGHT_M, "candidates": [_history(c) for c in candidates], "matrix": matrix}
    if mode == "calculate":
        problem = Problem(tuple(group.id for group in groups), tuple(len(group.people) for group in groups),
                          tuple(code for code, _ in selections), tuple(places for _, places in selections),
                          tuple(tuple(edge.distance if not edge.blocks else None for edge in row) for row in edges))
        result.update(objective=objective, greedy=_plan(problem, edges, greedy(problem)),
                      exact={key: _plan(problem, edges, solve(problem, key)) for key in OBJECTIVES},
                      order_sensitivity=order_sensitivity(problem))
    return result
