"""Deterministic reporting, pressure and documented access over one publication."""

from collections import defaultdict
from datetime import datetime, time, timedelta
from statistics import median

from .history import last_report, night_totals, snapshot_facts, timestamp, window
from .ranking import IST, MAX_SNAPSHOT_AGE_DAYS, MAX_STRAIGHT_M, ShelterFacts, haversine_m
from .suitability import Category, Person, Verdict, assess

# Same curated reference points as the offline pickup selector.
LANDMARKS = (
    ("kashmere", "Kashmere Gate ISBT", (28.6676, 77.2283)),
    ("new-delhi", "New Delhi Railway Station", (28.643, 77.2194)),
    ("jama-masjid", "Jama Masjid", (28.6507, 77.2334)),
    ("aiims", "AIIMS", (28.5672, 77.21)),
    ("nizamuddin", "Nizamuddin Station", (28.5888, 77.2536)),
)
SCENARIOS = (
    ("women", "Adult woman", (Person(Category.WOMAN),)),
    ("men", "Adult man", (Person(Category.MAN),)),
    ("family", "Woman and child", (Person(Category.WOMAN), Person(Category.CHILD))),
    ("transgender", "Transgender adult", (Person(Category.TRANSGENDER),)),
    ("wheelchair", "Adult woman using a wheelchair", (Person(Category.WOMAN, wheelchair=True),)),
    ("deaddiction", "Adult man seeking de-addiction support", (Person(Category.MAN, deaddiction=True),)),
)
MAX_DIRECTORY = 1000
MAX_CLARIFICATIONS = 3


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _status(count, filed, capacity) -> str:
    if count is None:
        return "missing"
    if filed is None:
        return "uncertain"
    if not capacity:
        return "no_capacity"
    if count > capacity:
        return "over"
    return "at" if count == capacity else "within"


def _shelter_row(shelter: ShelterFacts) -> dict:
    counts = [n.count for n in shelter.nights if n.count is not None]
    comparable = counts if shelter.capacity else []
    exceedances = [c - shelter.capacity for c in comparable if c > shelter.capacity]
    peak = max(counts, default=None)
    return {
        "code": shelter.code,
        "name": shelter.name[:250],
        "type": shelter.shelter_type,
        "capacity": shelter.capacity,
        "located": shelter.lat is not None,
        "reported_nights": len(counts),
        "timestamped_nights": sum(n.reported_at is not None for n in shelter.nights),
        "comparable_nights": len(comparable),
        "exceedance_nights": len(exceedances),
        "exact_capacity_nights": sum(c == shelter.capacity for c in comparable),
        "peak_count": peak,
        "peak_ratio": peak / shelter.capacity if comparable else None,
        "max_exceedance": max(exceedances, default=0) if comparable else None,
        "night_counts": [n.count for n in shelter.nights],
        "night_status": [_status(n.count, n.reported_at, shelter.capacity) for n in shelter.nights],
    }


def _coverage(rows: list[dict], nights: int) -> dict:
    count = len(rows)
    possible = count * nights
    reported = sum(r["reported_nights"] for r in rows)
    timestamped = sum(r["timestamped_nights"] for r in rows)
    return {
        "shelters": count,
        "shelter_nights": possible,
        "reported_shelter_nights": reported,
        "timestamped_shelter_nights": timestamped,
        "reporting_completeness": _ratio(reported, possible),
        "timestamped_completeness": _ratio(timestamped, possible),
        "all_nights": sum(nights > 0 and r["reported_nights"] == nights for r in rows),
        "intermittent": sum(0 < r["reported_nights"] < nights for r in rows),
        "silent": sum(nights > 0 and not r["reported_nights"] for r in rows),
        "missing_latest": sum(bool(nights) and r["night_counts"][-1] is None for r in rows),
        "without_coordinates": sum(not r["located"] for r in rows),
        "zero_capacity": sum(r["capacity"] == 0 for r in rows),
        "unknown_capacity": sum(r["capacity"] is None for r in rows),
        "comparable_shelter_nights": sum(r["comparable_nights"] for r in rows),
        "exceedance_shelter_nights": sum(r["exceedance_nights"] for r in rows),
        "exact_capacity_shelter_nights": sum(r["exact_capacity_nights"] for r in rows),
        "repeat_exceedance_shelters": sum(r["exceedance_nights"] >= 2 for r in rows),
    }


def _daily(shelters, days) -> list[dict]:
    daily = []
    for i, day in enumerate(days):
        stats = night_totals(shelters, i)
        # Use midnight starting the next local date as the comparison reference.
        # Some filings precede that reference time. Keep their counts, omit them from this statistic.
        boundary = datetime.combine(day + timedelta(days=1), time.min, IST)
        filings = [s.nights[i].reported_at for s in shelters if s.nights[i].reported_at is not None]
        hours = [(t - boundary).total_seconds() / 3600 for t in filings if t >= boundary]
        daily.append({
            "night": day.isoformat(),
            **stats,
            "reporting_coverage": _ratio(stats["reporting"], stats["locations"]),
            "known_capacity_coverage": _ratio(stats["reporting_capacity"], stats["capacity"]),
            "comparable_occupancy": _ratio(stats["comparable_occupied"], stats["reporting_capacity"]),
            "filing_delay": {
                "samples": len(hours),
                "before_reference": len(filings) - len(hours),
                "median_hours": round(median(hours), 2) if hours else None,
                "max_hours": round(max(hours), 2) if hours else None,
                "latest_filed_at": max(filings).isoformat() if filings else None,
            },
        })
    return daily


def _nearest(candidate) -> dict | None:
    if candidate is None:
        return None
    distance, shelter, assessment = candidate
    return {
        "code": shelter.code, "name": shelter.name[:250], "straight_m": round(distance, 1),
        "verdict": assessment.verdict.value, "last_report": last_report(shelter),
        "notes": [c.reason for c in assessment.checks if c.verdict is not Verdict.YES],
    }


def proximity(shelters: list[ShelterFacts], recent_night: str | None) -> dict:
    """Search only the referral radius. Suitability is computed once per scenario."""
    comparisons = []
    located = [s for s in shelters if s.lat is not None and s.lng is not None]
    distances = {}
    for key, _, origin in LANDMARKS:
        nearby = [(haversine_m(origin, (s.lat, s.lng)), s) for s in located]
        distances[key] = sorted(
            ((d, s) for d, s in nearby if d <= MAX_STRAIGHT_M),
            key=lambda item: (item[0], item[1].code),
        )
    on_recent_night = {
        s.code for s in located if recent_night and
        any(n.reported_at and n.observed_night.isoformat() == recent_night for n in s.nights)
    }
    for scenario, _, group in SCENARIOS:
        assessments = {s.code: assess(s.name, list(group)) for s in located}
        for landmark, _, _ in LANDMARKS:
            ranked = [(d, s, assessments[s.code]) for d, s in distances[landmark]]
            by_verdict = defaultdict(list)
            for candidate in ranked:
                by_verdict[candidate[2].verdict].append(candidate)
            supported = by_verdict[Verdict.YES]
            unknown = by_verdict[Verdict.UNKNOWN]
            possible = [c for c in ranked if c[2].verdict is not Verdict.NO]
            comparisons.append({
                "scenario": scenario, "landmark": landmark, "within_scope": len(ranked),
                "verdict_counts": {v.value: len(by_verdict[v]) for v in Verdict},
                "nearest": _nearest(next(iter(ranked), None)),
                "nearest_not_ruled_out": _nearest(next(iter(possible), None)),
                "nearest_supported": _nearest(next(iter(supported), None)),
                "documented_distance_gap_m": round(supported[0][0] - ranked[0][0], 1) if supported else None,
                "recent_supported": sum(s.code in on_recent_night for _, s, _ in supported),
                "recent_unknown": sum(s.code in on_recent_night for _, s, _ in unknown),
                "clarification": [_nearest(c) for c in unknown[:MAX_CLARIFICATIONS]],
            })
    return {
        "radius_m": MAX_STRAIGHT_M,
        "recent_evidence_night": recent_night,
        "scenarios": [{"id": key, "label": label} for key, label, _ in SCENARIOS],
        "landmarks": [{"id": key, "label": label} for key, label, _ in LANDMARKS],
        "comparisons": comparisons,
    }


def analyze(snapshot: dict) -> dict:
    days = window(snapshot)
    shelters = snapshot_facts(snapshot, days)
    rows = [_shelter_row(s) for s in shelters]
    by_type = defaultdict(list)
    for row in rows:
        by_type[row["type"]].append(row)
    cohort = [s for s in shelters if days and s.capacity and
              all(n.count is not None and n.reported_at is not None for n in s.nights)]
    daily = _daily(shelters, days)
    for i, night in enumerate(daily):
        cohort_stats = night_totals(cohort, i)
        capacity = cohort_stats["reporting_capacity"]
        occupied = cohort_stats["comparable_occupied"]
        night["cohort"] = {
            "shelters": len(cohort), "capacity": capacity, "occupied": occupied,
            "occupancy": _ratio(occupied, capacity),
        }
    latest = next((n["night"] for n in reversed(daily) if n["timestamped_reporting"]), None)
    fetched = timestamp(snapshot.get("fetched_at"))
    recent = latest if latest and fetched and (
        fetched.astimezone(IST).date() - datetime.fromisoformat(latest).date()
    ).days <= MAX_SNAPSHOT_AGE_DAYS else None
    # Bounded detail payload; preserve exact aggregates if the public listing grows.
    rows.sort(key=lambda r: (-r["exceedance_nights"], r["reported_nights"], r["code"]))
    return {
        "window": [d.isoformat() for d in days],
        "latest_timestamped_night": latest,
        "summary": _coverage(rows, len(days)),
        "nightly": daily,
        "by_type": [{"type": kind, **_coverage(by_type[kind], len(days))} for kind in sorted(by_type)],
        "directory_truncated": len(rows) > MAX_DIRECTORY,
        "directory": rows[:MAX_DIRECTORY],
        "proximity": proximity(shelters, recent),
    }
