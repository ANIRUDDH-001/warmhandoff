"""Independent Cartesian-product oracle and frozen seeded allocation evaluation."""

import argparse
import json
from collections import Counter
from itertools import permutations, product
from math import fsum
from random import Random
from statistics import median
from time import perf_counter_ns

from warmhandoff.domain.allocation import Problem, greedy, solve

SEED = 20261218
SAMPLES = 750


def oracle(problem, objective):
    """Enumerate every full vector and reject invalid vectors from scratch."""
    n, m = len(problem.ids), len(problem.codes)
    best = None
    for vector in product(range(-1, m), repeat=n):
        assigned = [(i, j) for i, j in enumerate(vector) if j >= 0]
        if any(problem.distances[i][j] is None for i, j in assigned):
            continue
        consumption = Counter()
        for i, j in assigned:
            consumption[j] += problem.sizes[i]
        if any(consumption[j] > problem.places[j] for j in consumption):
            continue
        groups = len(assigned)
        people = sum(problem.sizes[i] for i, j in assigned)
        distance = fsum(problem.distances[i][j] for i, j in assigned)
        mapping = {problem.ids[i]: problem.codes[j] for i, j in assigned}
        tie = tuple((group not in mapping, mapping.get(group, "")) for group in sorted(problem.ids))
        score = (-groups, -people) if objective == "groups" else (-people, -groups)
        key = (*score, distance, tie)
        if best is None or key < best[0]:
            best = key, tuple(None if j == -1 else j for j in vector)
    return best[1]


def make(sizes, places, distances):
    return Problem(tuple(f"g{i+1}" for i in range(len(sizes))), tuple(sizes),
                   tuple(f"S{i+1}" for i in range(len(places))), tuple(places), tuple(map(tuple, distances)))


def cases(seed=SEED, count=SAMPLES):
    yield make([2, 3], [3, 2], [[1, 2], [1, None]])  # capacity competition
    yield make([2, 2], [2, 2], [[1, 1], [1, 1]])  # tie, exact fit, greedy optimal
    yield make([3, 1, 1], [3], [[1], [2], [2]])  # objective reversal
    yield make([8, 8], [7, 0], [[1, None], [None, None]])  # oversized and excluded
    yield make([1] * 5, [5] * 8, [[3] * 8] * 5)  # dense maximum, 59,049 complete vectors
    rng = Random(seed)
    for _ in range(count):
        n, m = rng.randint(2, 5), rng.randint(1, 8)
        sizes = [rng.randint(1, 8) for _ in range(n)]
        places = [rng.randint(0, 12) for _ in range(m)]
        distances = [[None if rng.randrange(3) == 0 else rng.randint(0, 120) * 100
                      for _ in range(m)] for _ in range(n)]
        yield make(sizes, places, distances)


def assert_valid(problem, plan):
    assert len(plan.assignments) == len(problem.ids)
    used = Counter()
    for i, j in enumerate(plan.assignments):
        if j is not None:
            assert problem.distances[i][j] is not None
            used[j] += problem.sizes[i]
    assert all(used[j] <= places for j, places in enumerate(problem.places))
    assert tuple(places - used[j] for j, places in enumerate(problem.places)) == plan.remaining
    assert sum(used.values()) == plan.people
    assert sum(j is not None for j in plan.assignments) == plan.groups


def distribution(samples):
    samples = sorted(samples)
    return {"median_ms": round(median(samples), 4),
            "p95_ms": round(samples[(95 * len(samples) + 99) // 100 - 1], 4),
            "max_ms": round(samples[-1], 4)}


def evaluate():
    metrics = Counter()
    timings = {"groups": [], "people": []}
    for problem in cases():
        metrics["scenarios"] += 1
        sequential = greedy(problem)
        assert_valid(problem, sequential)
        optima = {}
        for mode in timings:
            started = perf_counter_ns()
            exact = solve(problem, mode)
            timings[mode].append((perf_counter_ns() - started) / 1e6)
            assert exact.assignments == oracle(problem, mode)
            assert exact == solve(problem, mode)
            assert_valid(problem, exact)
            metrics[f"{mode}_oracle_matches"] += 1
            optima[mode] = exact
        exact = optima["groups"]
        people = optima["people"]
        assert (exact.groups, exact.people, -exact.distance) >= (sequential.groups, sequential.people, -sequential.distance)
        metrics["more_groups"] += exact.groups > sequential.groups
        metrics["groups_gained"] += exact.groups - sequential.groups
        metrics["more_people"] += exact.people > sequential.people
        metrics["fewer_people"] += exact.people < sequential.people
        metrics["people_delta"] += exact.people - sequential.people
        metrics["same_full_objective"] += (exact.groups, exact.people, exact.distance) == (
            sequential.groups, sequential.people, sequential.distance)
        same_coverage = (exact.groups, exact.people) == (sequential.groups, sequential.people)
        metrics["shorter_same_coverage"] += same_coverage and exact.distance < sequential.distance
        metrics["meters_saved_same_coverage"] += (sequential.distance - exact.distance) if same_coverage else 0
        metrics["longer_with_changed_coverage"] += not same_coverage and exact.distance > sequential.distance
        metrics["shorter_with_changed_coverage"] += not same_coverage and exact.distance < sequential.distance
        metrics["meters_delta_changed_coverage"] += (exact.distance - sequential.distance) if not same_coverage else 0
        metrics["people_first_changes_coverage"] += people.groups != exact.groups
        metrics["people_first_people_gained"] += people.people - exact.people
        metrics["people_first_groups_lost"] += exact.groups - people.groups
        orders = [greedy(problem, order) for order in permutations(range(len(problem.ids)))]
        metrics["order_changes_coverage"] += len({(plan.groups, plan.people) for plan in orders}) > 1
        metrics["order_changes_objective"] += len({(plan.groups, plan.people, plan.distance) for plan in orders}) > 1
        metrics["best_greedy_order_matches_groups_first"] += any(
            (plan.groups, plan.people, plan.distance) == (exact.groups, exact.people, exact.distance) for plan in orders)
    return {"seed": SEED, "counts": dict(metrics), "solver": {mode: distribution(t) for mode, t in timings.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(evaluate(), indent=2))
