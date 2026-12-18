"""Read-time facts for sanitized snapshots, including legacy publications."""

from collections import defaultdict
from datetime import date, datetime
from math import isfinite

from .ranking import IST, NightCount, ShelterFacts

SHELTER_TYPES = ("rcc", "porta_cabin", "tent", "special_drive", "temporary", "summer")
DELHI = (28.35, 28.95, 76.80, 77.40)


def timestamp(value: str | None) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None
    return parsed if parsed.utcoffset() is not None else None


def filing_time(value: str | None, night: date, cutoff: datetime | None) -> datetime | None:
    filed = timestamp(value)
    if filed and cutoff and filed <= cutoff and filed.astimezone(IST).date() >= night:
        return filed
    return None


def coordinates(row: dict) -> tuple[float | None, float | None]:
    lat, lng = row.get("lat"), row.get("lng")
    if all(type(v) in (int, float) and isfinite(v) for v in (lat, lng)):
        south, north, west, east = DELHI
        if south <= lat <= north and west <= lng <= east:
            return lat, lng
    return None, None


def listed_capacity(row: dict) -> int | None:
    cap = row.get("capacity")
    return cap if type(cap) is int and cap >= 0 else None


def window(snapshot: dict) -> tuple[date, ...]:
    days = snapshot.get("nights")
    if days is None:  # Some older consumers store the dates only on the rows.
        days = [n["night"] for s in snapshot["shelters"] for n in s["nights"]]
    return tuple(sorted({date.fromisoformat(d) for d in days})[-7:])


def snapshot_facts(snapshot: dict, days: tuple[date, ...]) -> list[ShelterFacts]:
    """One observation per shelter/date. Valid filing wins, then latest filing.

    An exact-time numerical conflict is ambiguous. Identical copies count once.
    """
    cutoff = timestamp(snapshot.get("fetched_at"))
    dates = {d.isoformat(): d for d in days}
    rows = {}
    cells = defaultdict(list)
    for row in snapshot["shelters"]:
        code = row["code"]
        rows.setdefault(code, row)
        for cell in row["nights"]:
            night = dates.get(cell["night"])
            count = cell.get("count")
            if night is None or type(count) is not int or count < 0:
                continue
            filed = filing_time(cell.get("reported_at"), night, cutoff)
            cells[code, night].append((count, filed))
    result = []
    for code, row in sorted(rows.items()):
        observations = []
        for night in days:
            values = cells[code, night]
            filed = max((t for _, t in values if t is not None), default=None)
            counts = {count for count, t in values if t == filed}
            count = counts.pop() if len(counts) == 1 else None
            observations.append(NightCount(night, count, filed if count is not None else None))
        result.append(ShelterFacts(code, row["name"], row["type"], listed_capacity(row),
                                   *coordinates(row), tuple(observations)))
    return result


def night_totals(shelters: list[ShelterFacts], index: int) -> dict:
    counts = [(s, s.nights[index]) for s in shelters] if index >= 0 else []
    reporting = [(s, n) for s, n in counts if n.count is not None]
    comparable = [(s, n) for s, n in reporting if s.capacity and s.capacity > 0]
    occupied = sum(n.count for _, n in reporting)
    comparable_occupied = sum(n.count for _, n in comparable)
    return {
        "locations": len(shelters),
        "capacity": sum(s.capacity or 0 for s in shelters),
        "capacity_known_shelters": sum(bool(s.capacity) for s in shelters),
        "reporting": len(reporting),
        "timestamped_reporting": sum(n.reported_at is not None for _, n in reporting),
        "uncertain_reporting": sum(n.reported_at is None for _, n in reporting),
        "comparable_reporting": len(comparable),
        "reporting_capacity": sum(s.capacity for s, _ in comparable),
        "occupied": occupied,
        "comparable_occupied": comparable_occupied,
        "occupied_without_capacity": occupied - comparable_occupied,
        "over_capacity": sum(n.count > s.capacity for s, n in comparable),
        "at_capacity": sum(n.count == s.capacity for s, n in comparable),
        "reported_zero_capacity": sum(s.capacity == 0 for s, _ in reporting),
        "reported_unknown_capacity": sum(s.capacity is None for s, _ in reporting),
    }


def last_report(shelter: ShelterFacts) -> dict:
    last = next((n for n in reversed(shelter.nights) if n.reported_at is not None), None)
    return night_json(last) if last else {"count": None, "night": None, "reported_at": None}


def night_json(night: NightCount) -> dict:
    return {
        "night": night.observed_night.isoformat(),
        "count": night.count,
        "reported_at": night.reported_at.isoformat() if night.reported_at else None,
    }


def city_summary(shelters: list[ShelterFacts], days: tuple[date, ...]) -> dict:
    index = len(days) - 1
    summary = night_totals(shelters, index)
    types = dict.fromkeys((*SHELTER_TYPES, *(s.shelter_type for s in shelters)))
    return {
        **summary,
        "shelters": len(shelters),
        "silent_all_week": sum(all(n.count is None for n in s.nights) for s in shelters),
        "over_capacity_last_night": summary["over_capacity"],
        "with_location": sum(s.lat is not None for s in shelters),
        "by_type": [{"type": kind, **night_totals([s for s in shelters if s.shelter_type == kind], index)}
                    for kind in types],
    }
