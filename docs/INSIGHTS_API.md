# Shelter intelligence API

`GET /insights` is a public, read-only route on the existing API Gateway proxy and API Lambda. It accepts no filters or intake. The client filters the returned directory and selects among predefined scenario comparisons locally. A shelter detail request is made only when someone opens a shelter.

## Response

The TypeScript contract lives in [frontend/src/insights.ts](../frontend/src/insights.ts). Counts are integers, a JSON null marks an unknown or inapplicable value, and ratios are fractions. Dates use Delhi calendar dates (`YYYY-MM-DD`). Timestamps are timezone-aware ISO 8601 unless otherwise noted.

| Field | Meaning |
|---|---|
| `schema_version` | `1` |
| `snapshot_id`, `source`, `page_generated_at`, `fetched_at`, `last_night` | Identity and provenance of the single published snapshot, with `last_night` the last source-column date |
| `window`, `latest_timestamped_night` | Up to seven distinct observed dates, increasing. The latter is the last date with a validated numerical report, or null. |
| `stale`, `ingest` | Stale if the latest validated night is absent or more than two Delhi calendar days before the request date. Ingest status uses the existing nullable shape `{ok, at, message}`, with Unix seconds for `at`. A failed ingest can accompany a successful historical response. |
| `summary`, `by_type[]` | Shelter counts, shelter-night completeness and denominators, latest gaps, persistent gaps, intermittent counts, unlocated records, zero vs unknown capacity, totals at/above capacity and repeated-pressure shelters. Types are the actual listing categories. |
| `nightly[]` | Count coverage, validated filing coverage, numerical population split, known listed capacity coverage, comparable occupancy and at/above-capacity counts. Includes fixed-cohort counts and filing time statistics. |
| `directory[]`, `directory_truncated` | Up to 1,000 shelter rows ordered by decreasing exceedance nights, increasing reporting nights and shelter code. Each row contains the public code/name/type, capacity, location flag, reporting and pressure statistics, and parallel `night_counts` and `night_status` arrays aligned with `window`. Aggregates cover the full snapshot even if directory rows are capped. |
| `proximity` | Five curated landmarks, six fixed scenarios, 12,000 m radius, and 30 comparisons. Each comparison includes counts by suitability verdict, nearest geolocated, nearest not ruled out, nearest label-supported, distance gap, latest validated evidence counts, and up to three shelters needing clarification. Distances are straight-line metres, sorted before rounding and then tied by code. |

The directory statuses are `missing`, `uncertain`, `no_capacity`, `over`, `at` and `within`. An unverified filing stays visible with its numerical count. The pressure numerator counts numerical observations at positive listed capacity, so an unverified count may contribute to the aggregate and still appear as `uncertain` in the matrix. The fixed cohort requires validated filings across every date. See the [verification definitions](PHASE3A_VERIFICATION.md#analytical-definitions).

An empty published snapshot can return `200` with empty arrays. With no published snapshot, the structured `503 no_data` response is `no-store`. The handler uses the existing request ID and JSON error conventions. A successful response has `Cache-Control: public, max-age=60, must-revalidate`; an exact `If-None-Match` for the resulting representation returns `304` and an empty body. Ingest status and staleness participate in the ETag. Each warm process keeps one analytics result tied to the current immutable snapshot object. Adopting a different S3 snapshot after the existing pointer recheck recomputes results. There are no scheduled jobs, provider routing calls or writes on this route.

## City and shelter compatibility

- The city keeps `occupied` as the total raw reported population. For occupancy use `comparable_occupied / reporting_capacity`, with `comparable_reporting` for the shelter denominator and `occupied_without_capacity` for the excluded population. The city and type rows include both numerical and timestamp-validated reporting counts. `over_capacity_last_night` requires positive listed capacity.
- City rows add `last_night_reported_at` and `observed_nights`. `last_night_count` includes numerical counts with uncertain provenance. `last` still represents the last timestamp-validated report. Shelter details retain the same night values and show unusable filing times as null.
- A capacity of zero is explicitly listed zero, null is unavailable, and neither enters a denominator. Existing publications are projected at read time. New snapshot summaries use the same projection, with the sanitized source rows preserved.
- The new frontend can use the Phase 2 city fields to calculate the comparable numerator and can still run the existing referral flow with a Phase 2 API. An unavailable or unsupported insights endpoint is handled within Shelter intelligence.
