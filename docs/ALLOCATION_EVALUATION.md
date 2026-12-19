# Allocation evaluation

This is simulated algorithm evaluation. Counts describe fictional placements under the specified constraints.

## Model

Let `x[g,s]` be binary for each feasible group–shelter pair, `n[g]` the group size, `c[s]` the simulated places, and `d[g,s]` the Haversine distance in metres. Sum over shelters for each group is at most one, and the sum of `n[g] × x[g,s]` over groups for each shelter is at most `c[s]`. All excluded edges have `x[g,s] = 0`. An all-zero row leaves that group unallocated.

Groups-first minimizes the tuple `(-Σx, -Σ(n × x), Σ(d × x), identifier_vector)`. People-first exchanges the first two entries. The final vector is in stable group ID order, ascending shelter code with an unallocated sentinel last. The implementation enumerates feasible prefixes, pruning edges with insufficient residual places. The worst case has 59,049 complete arrangements plus shorter prefixes. The sequential baseline uses the same matrix, takes each group in input order and chooses its nearest edge with enough places at that step. It is a simplified allocation baseline. D-40 governs the operational first-contact workflow separately.

## Frozen reproducible experiment

```sh
uv run --locked --project backend python backend/eval/allocation_eval.py
uv run --locked --project backend python scripts/e2e/allocation_fixture.py --benchmark
```

Five fixed problems cover conflict, ties, exact capacity, oversized groups, all excluded outcomes, objective reversal and dense maximum size. Seed `20261218` draws another 750 problems using independent uniform group count (2–5), shelter count (1–8), group sizes (1–8), simulated places (0–12), and distances from 0 to 12 km in 100 m steps on open edges. Each edge is independently closed with probability one third. That distribution is a reproducible synthetic test of the solver. Separate feasibility and API tests exercise actual DUSIB labels, unknowns, wheelchair and de-addiction protections, distance exclusions, and explicit per-pair confirmation. The historical datasets and prior evaluations are untouched.

The oracle enumerates every complete Cartesian-product assignment, recomputes capacity and score from scratch and compares the entire winning assignment in each mode. The experiment checks repeated exact solutions and validates capacity, admissible edges, and one whole assignment per group for both exact solutions and the displayed-order baseline. It enumerates every greedy input order (up to 120).

**Claim scope (red-team F-16).** The oracle receives the already-built problem (`Problem`, `solve`, `greedy`), so "matches the exact optimum" covers the solver only. It does not cover `feasible_matrix`, which turns DUSIB labels, distances and confirmations into open or closed edges. That filter is covered separately, by the feasibility and API tests named above and by the Phase 4 independent oracle run recorded in `docs/FINAL_VERIFICATION.md`.

| Observation | Result |
|---|---:|
| Scenarios and exact matches | 755 cases, 755/755 matches in each mode |
| Observed capacity, closed-edge or split-group violations | 0 |
| More groups with groups-first vs displayed greedy | 54 scenarios, 55 additional groups |
| People placed with groups-first vs displayed greedy | More in 97, fewer in 3, net +386 |
| Same group, people and distance objective as greedy | 594 scenarios |
| Same coverage, shorter summed distance | 60 scenarios, 192.100 km total reduction across those cases |
| Coverage changed | Distance rose in 78, fell in 22, and tied in 1. Net +456.605 km across the changed-coverage cases |
| Switching to people-first changed coverage | 6 scenarios, +13 people and −6 complete groups in total |
| Greedy order changed coverage | 211 scenarios |
| Greedy order changed coverage or distance | 286 scenarios |
| At least one greedy permutation matched the exact groups-first objective | 755 scenarios |

The last row reflects an exhaustive order sweep with hindsight. The actual sequential comparison uses the displayed order. When coverage changes, summed travel includes different numbers or sizes of groups. The distance is summed per trip and does not weight by passenger count or approximate travel time.

## Demonstration and fairness

The archived 18 December local test uses the sanitized **17 December 18:09 IST** publication. The capacity example uses shelter 191 (Kabir Basti) and 202 (Pushta Usmanpur), both with DUSIB women's labels. Both fictional groups are picked up at Kashmere Gate ISBT. Two simulated places at 202 can fit the first group of two. The three-person group fits only at 191, whose three simulated places are consumed by the first group if processed there first. Greedy places one group and two people (~1.99 km). The exact plan places both groups and all five people (~5.47 km) by moving the smaller group to 202. Reordering greedy also solves this instance. Other presets exercise equal coverage, incomplete coverage, missing simulation confirmation, total exclusion and the objective reversal.

Groups-first may favour smaller groups. In the reversal preset, three simulated places can accommodate two individuals or one group of three. Groups-first chooses two complete groups and two people while people-first chooses one group and three people. No demographic weights enter the objectives. Humanitarian decisions also depend on needs, urgency, consent, travel conditions and live coordination that the simulation does not model.

## Local performance

One Windows run using the locked Python 3.12.15 environment measured the pure solver across all 755 cases. Groups-first took 0.049 ms median, 0.829 ms p95 and 94.672 ms maximum. People-first took 0.043 ms median, 0.781 ms p95 and 90.592 ms maximum. These measurements exclude oracle and permutation timings.

The fixture benchmark exercised the in-process HTTP handler with five groups and eight archived candidates, real session verification, mocked snapshot and quota I/O, and 100 warm requests per mode. Assessment took 4.22 ms median and 6.91 ms p95 at 14,284 response bytes. Calculation took 13.01 ms median and 21.04 ms p95 at 16,975 bytes, including both objectives and the full order sweep. The case includes excluded edges. This benchmark excludes Lambda startup, gateway, network, and DynamoDB/S3 time.
