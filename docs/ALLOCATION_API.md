# Allocation explorer API

`POST /allocation/explore` uses the existing HTTP API proxy and API Lambda. Send a volunteer bearer token obtained from `POST /sessions` and a JSON body. The two modes share the dedicated allocation quota of 10 requests per workspace and 30 globally per minute, with `Retry-After` on a 429. Session creation has its existing separate limit.

## Assess a scenario

```json
{
  "mode": "assess",
  "groups": [
    {"id": "g1", "landmark": "kashmere", "people": [
      {"category": "woman", "needs": {"wheelchair": "yes", "deaddiction": "no", "unwell": "no"}}
    ]},
    {"id": "g2", "landmark": "kashmere", "people": [
      {"category": "woman", "needs": {"wheelchair": "no", "deaddiction": "no", "unwell": "no"}}
    ]}
  ],
  "candidates": [{"code": "191", "places": 2}]
}
```

- Send 2–5 unique group IDs, `g1` through `g999999`, and 1–8 people per group. The array length is the positive integer size. Each person uses the existing intake categories and all three need fields, with `yes`, `no` or `unknown` values.
- Send 1–8 unique shelter codes, 1–6 ASCII alphanumeric characters. Each must exist in the publication. `places` is an integer from 0 to 500. Enter zero explicitly when no simulated places are confirmed. Listed capacity, observed counts and their timestamps come from the report. They have no role in the capacity budget.
- Supported pickup IDs are `kashmere`, `new-delhi`, `jama-masjid`, `aiims` and `nizamuddin`. The server resolves the coordinates. A shelter needs valid coordinates within the existing Delhi bounds and must be within 12,000 straight-line metres of the selected pickup.
- Query parameters, extra fields, duplicate object keys, duplicate IDs and duplicate confirmation references are rejected. The existing body limit is 20,000 decoded characters.

The response has `mode`, `schema_version: 1`, `simulation: true`, `radius_m`, `snapshot` and `candidates`. The snapshot gives ID, source, fetch time, page generation time and last observed night. Candidate rows include name, code, type, listed capacity, simulated places, latest numerical or missing observation with its own filing time, and last validated report. A historical count of zero is retained. Missing observations or timestamps are null.

`matrix` has a row for every group and shelter in request order. Each row includes `group_id`, `code`, `verdict`, individual suitability `checks`, `distance_m`, `blocks`, optional `confirmation` reference and `simulated_confirmation`. Blocks are `incompatible`, `needs_confirmation`, `outside_radius`, `missing_coordinates` or `insufficient_capacity`. Distance is null for unusable coordinates. The existing documented compatibility rules apply to every member. An undecided wheelchair or de-addiction need adds a clarification. Step-free access stays unknown when the listing only says ground floor or labels the shelter for disabled people. A dedicated de-addiction or recovery shelter retains its existing exclusion rules.

## Calculate allocations

Resend the assessed groups and candidates with `mode: "calculate"`. Add `snapshot_id` from the assessment, `objective: "groups"` or `"people"`, and a `confirmations` array. Send an empty array when there are no confirmations. Include a returned confirmation reference only when the user explicitly assumes all unknowns on that specific pair are satisfied. References are offered for pairs where suitability is the only block. A reference binds the workspace, publication, group members and declared needs, pickup, shelter and simulated places. Reusing one after those inputs change returns 409. These references represent fictional assumptions.

The response repeats the assessment with the applied blocks and confirmations, and adds:

| Field | Meaning |
|---|---|
| `greedy` | Sequential nearest feasible allocation in the submitted group order, with shelter code resolving distance ties |
| `exact.groups`, `exact.people` | Exact groups-first and people-first plans |
| `objective` | Selected exact plan for display |
| `order_sensitivity` | Number of greedy permutations at each group and person count, plus min/max summed distance at that coverage |

Plans include group and person counts in both allocation states, summed straight-line metres per assigned group, remaining simulated places by shelter code and one assignment per group. A null shelter code means unallocated. `capacity_used` means the group had a feasible edge before allocation. `no_eligible_shelter` includes the union of pair blocks. The matrix retains the reasons for each pair. `nearer_capacity_used` identifies initially feasible nearer shelters that could fit the group only by changing another assignment in the plan. The server compares unrounded distances and serializes metres to three decimal places. Exact ties order group IDs lexically and prefer the smaller lexical shelter code, with unallocated after shelter codes.

Successful and error responses use `Cache-Control: private, no-store` and include `X-Request-Id` when the gateway supplies one. Errors retain `error.code`, `error.message` and `error.request_id`. Expect 400 for invalid inputs, 401 for an invalid volunteer session, 409 for changed publication or stale confirmation, 429 for rate limiting and 503 when there is no publication or the service is busy. No allocation inputs, outputs or confirmation references are persisted. Only the existing quota table counters are written. The feature makes no provider routing calls and creates no referral, hold, caretaker pool update or scheduled expiry.
