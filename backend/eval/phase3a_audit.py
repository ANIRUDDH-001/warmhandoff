"""Recalculate Phase 3A measurements directly from the two sanitized archives."""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from time import perf_counter

ARCHIVE = Path(__file__).resolve().parent / "data"
IST = timezone(timedelta(hours=5, minutes=30))
ORIGINS = {
    "kashmere": (28.6676, 77.2283),
    "aiims": (28.5672, 77.21),
    "nizamuddin": (28.5888, 77.2536),
}


def distance(origin, shelter):
    # Chord length between two unit vectors, converted to a great-circle arc.
    def vector(point):
        lat, lng = map(math.radians, point)
        return (math.cos(lat) * math.cos(lng), math.cos(lat) * math.sin(lng), math.sin(lat))

    return 2 * 6_371_000 * math.asin(math.dist(vector(origin), vector(shelter)) / 2)


def valid_location(row):
    lat, lng = row["lat"], row["lng"]
    return lat is not None and lng is not None and 28.35 <= lat <= 28.95 and 76.8 <= lng <= 77.4


def verdict(row, scenario):
    # This narrow oracle starts from the labels captured in the archives.
    label = row["labels"]
    if label.get("recovery") or (label.get("deaddiction") and not label.get("mixed_floors")
                                 and scenario != "deaddiction"):
        return "no"
    if scenario == "deaddiction":
        if label.get("women"):
            return "no"
        if label.get("men") and label.get("deaddiction") and not label.get("mixed_floors"):
            return "yes"
        return "unknown"
    if label.get("women"):
        return "yes" if scenario == "women" else "unknown"
    if label.get("family"):
        return "yes" if scenario == "family" else "unknown"
    return "no" if label.get("men") else "unknown"


def audit(snapshot):
    days = sorted(set(snapshot["nights"]))
    cutoff = datetime.fromisoformat(snapshot["fetched_at"])
    rows = {r["code"]: r for r in snapshot["shelters"]}
    assert len(rows) == len(snapshot["shelters"])
    counts, filed = {}, {}
    for code, row in rows.items():
        assert len({n["night"] for n in row["nights"]}) == len(row["nights"])
        for cell in row["nights"]:
            if cell["night"] in days and cell["count"] is not None:
                key = (code, cell["night"])
                counts[key] = cell["count"]
                report_time = cell["reported_at"]
                if report_time:
                    t = datetime.fromisoformat(report_time)
                    if t <= cutoff and t.astimezone(IST).date().isoformat() >= cell["night"]:
                        filed[key] = t
    caps = {code: row["capacity"] for code, row in rows.items() if row["capacity"] and row["capacity"] > 0}
    cohort = [code for code in caps if all((code, day) in filed for day in days)]
    reported = Counter(code for code, _ in counts)
    exceeds = Counter(code for (code, _), count in counts.items() if code in caps and count > caps[code])
    nightly = []
    for day in days:
        population = {code: n for (code, d), n in counts.items() if d == day}
        comparable = population.keys() & caps.keys()
        matched_count = sum(population[c] for c in comparable)
        matched_places = sum(caps[c] for c in comparable)
        nightly.append({
            "night": day, "reporting": len(population), "timestamped_reporting": sum(d == day for _, d in filed),
            "occupied": sum(population.values()), "comparable_reporting": len(comparable),
            "capacity": sum(caps.values()), "reporting_capacity": matched_places, "comparable_occupied": matched_count,
            "occupied_without_capacity": sum(population.values()) - matched_count,
            "over_capacity": sum(population[c] > caps[c] for c in comparable),
            "at_capacity": sum(population[c] == caps[c] for c in comparable),
            "cohort": {
                "shelters": len(cohort), "capacity": sum(caps[c] for c in cohort),
                "occupied": sum(population[c] for c in cohort),
                "occupancy": sum(population[c] for c in cohort) / sum(caps[c] for c in cohort) if cohort else None,
            },
        })
    summary = {
        "shelters": len(rows), "shelter_nights": len(rows) * len(days),
        "reported_shelter_nights": len(counts), "timestamped_shelter_nights": len(filed),
        "all_nights": sum(n == len(days) for n in reported.values()),
        "intermittent": sum(n < len(days) for n in reported.values()),
        "silent": len(rows) - len(reported),
        "missing_latest": len(rows) - nightly[-1]["reporting"],
        "without_coordinates": sum(not valid_location(row) for row in rows.values()),
        "repeat_exceedance_shelters": sum(total >= 2 for total in exceeds.values()),
    }
    comparisons = []
    latest = max(d for _, d in filed)
    for landmark, origin in ORIGINS.items():
        close = sorted((distance(origin, (r["lat"], r["lng"])), code)
                       for code, r in rows.items() if valid_location(r))
        close = [(d, code) for d, code in close if d <= 12_000]
        for scenario in ("women", "family", "wheelchair", "deaddiction"):
            categories = {code: verdict(rows[code], scenario) for _, code in close}
            possible = [(d, c) for d, c in close if categories[c] in ("unknown", "yes")]
            supported = [(d, c) for d, c in close if categories[c] == "yes"]

            def nearest(group):
                return {"code": group[0][1], "straight_m": round(group[0][0], 1)} if group else None

            comparisons.append({
                "scenario": scenario, "landmark": landmark, "within_scope": len(close),
                "verdict_counts": {v: sum(x == v for x in categories.values()) for v in ("yes", "unknown", "no")},
                "nearest": nearest(close), "nearest_not_ruled_out": nearest(possible), "nearest_supported": nearest(supported),
                "documented_distance_gap_m": round(supported[0][0] - close[0][0], 1) if supported else None,
                "recent_supported": sum((code, latest) in filed for _, code in supported),
                "recent_unknown": sum((code, latest) in filed and categories[code] == "unknown" for _, code in possible),
            })
    return {"snapshot_id": snapshot["snapshot_id"], "days": days, "summary": summary, "nightly": nightly,
            "repeated_codes": dict(sorted((code, n) for code, n in exceeds.items() if n >= 2)),
            "comparisons": comparisons}


def verify(reference, output):
    def match_subset(want, actual, context):
        for key, value in want.items():
            got = actual[key]
            if isinstance(value, dict):
                match_subset(value, got, f"{context}.{key}")
            else:
                assert got == value, (context, key, value, got)

    assert reference["days"] == output["window"]
    match_subset(reference["summary"], output["summary"], "summary")
    for expected, actual in zip(reference["nightly"], output["nightly"], strict=True):
        match_subset(expected, actual, expected["night"])
    repeated = {r["code"]: r["exceedance_nights"] for r in output["directory"] if r["exceedance_nights"] >= 2}
    assert repeated == reference["repeated_codes"]
    comparisons = {(c["scenario"], c["landmark"]): c for c in output["proximity"]["comparisons"]}
    for row in reference["comparisons"]:
        key = row["scenario"], row["landmark"]
        match_subset(row, comparisons[key], key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Compare the independent results to production")
    parser.add_argument("--benchmark", action="store_true", help="Time ten production analyses of each archive")
    args = parser.parse_args()
    for path in sorted(ARCHIVE.glob("20261217T*.json")):
        snapshot = json.loads(path.read_bytes())
        reference = audit(snapshot)
        if args.verify or args.benchmark:
            from warmhandoff.domain.insights import analyze

            actual = analyze(snapshot)
            verify(reference, actual)
            reference["agreement"] = "exact on checked fields"
            raw = json.dumps(actual).encode()
            reference["analytics_bytes"] = len(raw)
            reference["gzip_bytes"] = len(gzip.compress(raw))
            if args.benchmark:
                times = []
                for _ in range(10):
                    start = perf_counter()
                    analyze(snapshot)
                    times.append((perf_counter() - start) * 1000)
                reference["uncached_ms"] = [round(x, 2) for x in (min(times), median(times), max(times))]
        print(json.dumps(reference, indent=2))


if __name__ == "__main__":
    main()
