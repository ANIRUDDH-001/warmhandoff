"""Exact, in-memory allocations for bounded fictional scenarios."""

from dataclasses import dataclass
from itertools import permutations
from math import fsum

from .history import DELHI
from .ranking import MAX_STRAIGHT_M, ShelterFacts, haversine_m
from .suitability import Check, Person, Suitability, Verdict, assess

MAX_GROUPS = 5
MAX_CANDIDATES = 8
OBJECTIVES = ("groups", "people")


@dataclass(frozen=True)
class Group:
    id: str
    people: tuple[Person, ...]
    pickup: tuple[float, float]
    unknown_needs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Candidate:
    facts: ShelterFacts
    places: int


@dataclass(frozen=True)
class Edge:
    suitability: Suitability
    distance: float | None
    blocks: tuple[str, ...]

    @property
    def can_confirm(self) -> bool:
        return self.blocks == ("needs_confirmation",)


def feasible_matrix(
    groups: tuple[Group, ...], candidates: tuple[Candidate, ...],
    confirmations: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[tuple[Edge, ...], ...]:
    return tuple(tuple(_edge(group, candidate, (group.id, candidate.facts.code) in confirmations)
                       for candidate in candidates) for group in groups)


def _edge(group: Group, candidate: Candidate, confirmed: bool) -> Edge:
    facts = candidate.facts
    suitability = assess(facts.name, list(group.people))
    if group.unknown_needs and suitability.verdict is not Verdict.NO:
        clarifications = tuple(Check(subject, Verdict.UNKNOWN, f"{subject} is undecided for someone in the group.")
                               for subject in group.unknown_needs)
        suitability = Suitability(Verdict.UNKNOWN, suitability.checks + clarifications)
    blocks = []
    if suitability.verdict is Verdict.NO:
        blocks.append("incompatible")
    if suitability.verdict is Verdict.UNKNOWN and not confirmed:
        blocks.append("needs_confirmation")
    lat, lng = facts.lat, facts.lng
    distance = None
    if (type(lat) in (float, int) and type(lng) in (float, int)
            and DELHI[0] <= lat <= DELHI[1] and DELHI[2] <= lng <= DELHI[3]):
        distance = haversine_m(group.pickup, (lat, lng))
        if distance > MAX_STRAIGHT_M:
            blocks.append("outside_radius")
    else:
        blocks.append("missing_coordinates")
    if len(group.people) > candidate.places:
        blocks.append("insufficient_capacity")
    return Edge(suitability, distance, tuple(blocks))


@dataclass(frozen=True)
class Problem:
    """Distances in request order; None denotes an excluded edge."""

    ids: tuple[str, ...]
    sizes: tuple[int, ...]
    codes: tuple[str, ...]
    places: tuple[int, ...]
    distances: tuple[tuple[float | None, ...], ...]


@dataclass(frozen=True)
class Plan:
    assignments: tuple[int | None, ...]
    remaining: tuple[int, ...]
    groups: int
    people: int
    distance: float


def summarize(problem: Problem, assignments: tuple[int | None, ...]) -> Plan:
    remaining = list(problem.places)
    people = 0
    distances = []
    for i, j in enumerate(assignments):
        if j is not None:
            remaining[j] -= problem.sizes[i]
            people += problem.sizes[i]
            distances.append(problem.distances[i][j])
    return Plan(assignments, tuple(remaining), len(distances), people, fsum(distances))


def solve(problem: Problem, objective: str = "groups") -> Plan:
    """Enumerate feasible prefixes and score each leaf for the selected objective."""
    if objective not in OBJECTIVES:
        raise ValueError("Unknown allocation objective")
    order = sorted(range(len(problem.ids)), key=problem.ids.__getitem__)
    shelters = sorted(range(len(problem.codes)), key=problem.codes.__getitem__)
    choices = [tuple(j for j in shelters if row[j] is not None) for row in problem.distances]
    remaining = list(problem.places)
    assignments = [None] * len(order)
    travel = [0.0] * len(order)
    best_key = None
    best = tuple(assignments)

    def visit(depth: int, groups: int, people: int) -> None:
        nonlocal best, best_key
        if depth == len(order):
            counts = (-groups, -people) if objective == "groups" else (-people, -groups)
            score = (*counts, fsum(travel))
            if best_key is not None and score > best_key[:3]:
                return
            key = (*score, tuple(
                problem.codes[assignments[i]] if assignments[i] is not None else "\uffff" for i in order
            ))
            if best_key is None or key < best_key:
                best_key, best = key, tuple(assignments)
            return
        i = order[depth]
        size = problem.sizes[i]
        for j in choices[i]:
            if remaining[j] >= size:
                remaining[j] -= size
                assignments[i] = j
                travel[depth] = problem.distances[i][j]
                visit(depth + 1, groups + 1, people + size)
                remaining[j] += size
        assignments[i] = None
        travel[depth] = 0.0
        visit(depth + 1, groups, people)

    visit(0, 0, 0)
    return summarize(problem, best)


def greedy(problem: Problem, order: tuple[int, ...] | None = None) -> Plan:
    """Allocate each whole group to its nearest remaining feasible shelter."""
    remaining = list(problem.places)
    assignments = [None] * len(problem.ids)
    for i in range(len(assignments)) if order is None else order:
        ranked = sorted((distance, problem.codes[j], j) for j, distance in enumerate(problem.distances[i])
                        if distance is not None and remaining[j] >= problem.sizes[i])
        if ranked:
            j = ranked[0][2]
            assignments[i] = j
            remaining[j] -= problem.sizes[i]
    return summarize(problem, tuple(assignments))


def order_sensitivity(problem: Problem) -> list[dict]:
    """One distance range per distinct coverage outcome over all greedy input orders."""
    outcomes = {}
    for order in permutations(range(len(problem.ids))):
        plan = greedy(problem, order)
        key = (plan.groups, plan.people)
        n, shortest, longest = outcomes.get(key, (0, plan.distance, plan.distance))
        outcomes[key] = n + 1, min(shortest, plan.distance), max(longest, plan.distance)
    return [{"groups": groups, "people": people, "orders": n,
             "min_distance_m": round(shortest, 3), "max_distance_m": round(longest, 3)}
            for (groups, people), (n, shortest, longest) in sorted(outcomes.items())]
