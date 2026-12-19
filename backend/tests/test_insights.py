import pytest

from warmhandoff.domain.insights import MAX_DIRECTORY, analyze

NIGHTS = ("2026-12-14", "2026-12-15", "2026-12-16")


def row(code, name, capacity, counts, *, lat=28.6676, lng=77.2283, kind="rcc"):
    return {"code": code, "name": name, "type": kind, "capacity": capacity, "lat": lat, "lng": lng,
            "nights": [
                {"night": night, "count": count, "reported_at": f"{file_day}T08:00:00+05:30" if count is not None else None}
                for night, count, file_day in zip(NIGHTS, counts, (*NIGHTS[1:], "2026-12-17"))
            ]}


def snapshot(*rows, nights=NIGHTS):
    return {"fetched_at": "2026-12-17T13:00:00+05:30", "nights": nights, "shelters": list(rows)}


def test_reporting_pressure_and_fixed_cohort_have_separate_denominators():
    a = row("001", "Hall", 10, (14, 10, 16))
    b = row("002", "Camp", 30, (None, 0, None), kind="tent")
    c = row("003", "Subway", 0, (20, None, None), lat=None)
    d = row("004", "Unknown capacity", -1, (None, None, 5))
    e = row("005", "Missed every night", None, (None, None, None), lat=0)
    out = analyze(snapshot(a, b, c, d, e))
    n1, n2, n3 = out["nightly"]
    assert [n["reporting"] for n in out["nightly"]] == [2, 2, 2]
    assert [n["reporting_capacity"] for n in out["nightly"]] == [10, 40, 10]
    assert [n["cohort"]["capacity"] for n in out["nightly"]] == [10, 10, 10]
    assert [n["comparable_occupancy"] for n in out["nightly"]] == [1.4, 0.25, 1.6]
    assert n1["occupied"] == 34 and n1["reported_zero_capacity"] == 1
    assert n3["occupied_without_capacity"] == 5 and n3["reported_unknown_capacity"] == 1
    assert n2["at_capacity"] == 1 and n2["over_capacity"] == 0
    assert n2["filing_delay"]["samples"] == 2 and n2["filing_delay"]["median_hours"] == 8
    assert n3["known_capacity_coverage"] == 0.25
    station = out["directory"][0]
    assert (station["code"], station["exceedance_nights"], station["comparable_nights"]) == ("001", 2, 3)
    assert (station["peak_count"], station["peak_ratio"], station["max_exceedance"]) == (16, 1.6, 6)
    expected = {
        "reported_shelter_nights": 6, "reporting_completeness": 0.4,
        "repeat_exceedance_shelters": 1, "silent": 1, "all_nights": 1, "intermittent": 3,
        "missing_latest": 3, "without_coordinates": 2, "zero_capacity": 1, "unknown_capacity": 2,
    }
    assert {k: out["summary"][k] for k in expected} == expected
    assert out["by_type"][1]["type"] == "tent"
    assert out["by_type"][1]["comparable_shelter_nights"] == 1


def test_empty_unreported_and_complete_windows():
    empty = analyze(snapshot(nights=()))
    assert empty["window"] == [] and empty["nightly"] == []
    assert empty["summary"]["all_nights"] == empty["summary"]["silent"] == 0
    none = analyze(snapshot(row("001", "Camp", None, (None, None, None))))
    assert none["summary"]["silent"] == 1 and none["summary"]["reporting_completeness"] == 0
    assert none["nightly"][0]["comparable_occupancy"] is None
    assert none["nightly"][0]["known_capacity_coverage"] is None
    complete = analyze(snapshot(row("001", "Camp", 1, (0, 0, 0))))
    assert complete["summary"]["all_nights"] == 1
    assert complete["summary"]["reporting_completeness"] == 1
    assert complete["nightly"][0]["comparable_occupancy"] == 0
    assert complete["directory"][0]["night_status"] == ["within"] * 3


def test_duplicates_do_not_inflate_date_or_shelter_counts():
    shelter = row("001", "Camp", 2, (1, 5, 3))
    later = {**shelter, "nights": [
        {"night": NIGHTS[0], "count": 4, "reported_at": "2026-12-15T09:00:00+05:30"},
        {"night": NIGHTS[1], "count": 8, "reported_at": shelter["nights"][1]["reported_at"]},
    ]}
    first = analyze(snapshot(shelter, nights=NIGHTS * 2))
    identical = analyze(snapshot(shelter, shelter, nights=NIGHTS * 2))
    assert identical == first
    replacement = analyze(snapshot(shelter, later))
    assert replacement["directory"][0]["night_counts"] == [4, None, 3]
    assert replacement["summary"]["shelters"] == 1
    assert replacement["summary"]["shelter_nights"] == 3


@pytest.mark.parametrize("invalid", [None, "invalid", "2026-12-18T01:00:00+05:30"])
def test_uncertain_count_is_retained_but_cannot_support_timing(invalid):
    s = row("001", "Shelter (Women)", 2, (None, None, 3))
    s["nights"][-1]["reported_at"] = invalid
    out = analyze(snapshot(s))
    last = out["nightly"][-1]
    assert last["occupied"] == 3 and last["reporting"] == 1
    assert last["timestamped_reporting"] == 0 and last["uncertain_reporting"] == 1
    assert last["filing_delay"]["median_hours"] is None
    assert out["directory"][0]["night_status"][-1] == "uncertain"
    assert out["proximity"]["recent_evidence_night"] is None


def comparison(out, scenario):
    return next(c for c in out["proximity"]["comparisons"]
                if c["scenario"] == scenario and c["landmark"] == "kashmere")


def test_proximity_ties_explicit_exclusion_and_unknown_support():
    women = row("001", "Shelter (Women) (Handicapped)", 10, (None, None, 2))
    men = row("002", "Shelter (Men)", 10, (None, None, 5))
    unknown = row("003", "Camp", 10, (None, None, 7), lat=28.66)
    far = row("004", "Women Shelter", 10, (1, 2, 3), lat=28.38)
    unlocated = row("005", "Women Shelter", 10, (1, 2, 3), lng=None)
    out = analyze(snapshot(men, women, far, unknown, unlocated))
    adult_man = comparison(out, "men")
    assert adult_man["nearest"]["code"] == "001" and adult_man["nearest"]["verdict"] == "no"
    assert adult_man["nearest_not_ruled_out"]["code"] == "002"
    assert adult_man["nearest_supported"]["code"] == "002" and adult_man["recent_supported"] == 1
    assert adult_man["documented_distance_gap_m"] == 0
    wheelchair = comparison(out, "wheelchair")
    assert wheelchair["nearest_supported"] is None
    assert wheelchair["verdict_counts"] == {"yes": 0, "unknown": 2, "no": 1}
    assert any("step-free" in msg for msg in wheelchair["clarification"][0]["notes"])
    deaddiction = comparison(out, "deaddiction")
    assert deaddiction["nearest_supported"] is None and deaddiction["recent_unknown"] == 2
    only_unknown = comparison(analyze(snapshot(unknown)), "men")
    assert only_unknown["within_scope"] == only_unknown["verdict_counts"]["unknown"] == 1
    empty = comparison(analyze(snapshot(far, unlocated)), "women")
    assert empty["within_scope"] == 0 and empty["nearest"] is None


def test_directory_limit_preserves_aggregate_population():
    out = analyze(snapshot(*(row(str(i), "Camp", None, (None, None, None), lat=None)
                             for i in range(MAX_DIRECTORY + 1))))
    assert out["summary"]["shelters"] == MAX_DIRECTORY + 1
    assert out["directory_truncated"] and len(out["directory"]) == MAX_DIRECTORY
