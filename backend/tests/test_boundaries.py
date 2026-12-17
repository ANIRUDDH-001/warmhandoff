"""Boundary conditions for production evidence and decisions, with expectations written by hand."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from warmhandoff.domain.ranking import (
    MAX_STRAIGHT_M, NightCount, Outcome, ShelterFacts, Tier, decide, evidence, haversine_m,
)
from warmhandoff.domain.suitability import Category, Person
from warmhandoff.ingest.parse import IST

T = datetime(2026, 12, 17, 23, 0, tzinfo=IST)
LAST = date(2026, 12, 16)
PICK = (28.6500, 77.2300)
M = Person(Category.MAN)
MEN = "Kali Mandir, Sector - 3 Rohini for Men"


def s(code="1", count=10, cap=50, filed=None, lat=28.651, lng=77.231, name=MEN, nights=None):
    nights = nights or (NightCount(LAST, count, filed or datetime(2026, 12, 17, 10, 0, tzinfo=IST)),)
    return ShelterFacts(code, name, "rcc", cap, lat, lng, tuple(nights))


@pytest.mark.parametrize("count,size,room", [(49, 1, True), (50, 1, False), (48, 2, True), (49, 2, False), (51, 1, False)])
def test_room_is_capacity_minus_count_at_least_group_size(count, size, room):
    assert evidence(s(count=count), LAST, T, size).had_room is room


def test_over_capacity_is_flagged_and_never_room():
    ev = evidence(s(count=51), LAST, T, 1)
    assert ev.over_capacity_recently and not ev.had_room


def test_report_filed_exactly_at_the_cut_off_counts_one_second_later_does_not():
    assert evidence(s(filed=T), LAST, T, 1).tier is Tier.A
    assert evidence(s(filed=T + timedelta(seconds=1)), LAST, T, 1).tier is Tier.C


def test_null_count_is_unknown_not_zero():
    ev = evidence(s(count=None), LAST, T, 1)
    assert ev.tier is Tier.C and ev.had_room is None


@pytest.mark.parametrize("cap", [0, None])
def test_zero_or_missing_capacity_never_shows_room(cap):
    d = decide([s(cap=cap, count=0)], [M], PICK, T)
    assert d.outcome is Outcome.ABSTAIN


def _at_distance(m):
    # one degree of latitude ≈ 111.2 km here; place the shelter due north of the pickup
    return PICK[0] + m / 111_195, PICK[1]


def test_twelve_km_boundary():
    lat_in, lng = _at_distance(MAX_STRAIGHT_M - 50)
    lat_out, _ = _at_distance(MAX_STRAIGHT_M + 50)
    assert haversine_m(PICK, (lat_in, lng)) < MAX_STRAIGHT_M < haversine_m(PICK, (lat_out, lng))
    assert decide([s(lat=lat_in, lng=lng)], [M], PICK, T).outcome is Outcome.RECOMMEND
    far = decide([s(lat=lat_out, lng=lng)], [M], PICK, T)
    assert far.outcome is Outcome.ABSTAIN and not far.options


@pytest.mark.parametrize("lat,lng", [(None, None), (None, 77.2), (28.6, None)])
def test_missing_coordinates_are_never_offered(lat, lng):
    d = decide([s(lat=lat, lng=lng)], [M], PICK, T)
    assert not d.options and len(d.no_location) == 1


def test_no_shelters_at_all_abstains():
    d = decide([], [M], PICK, T)
    assert d.outcome is Outcome.ABSTAIN and not d.options


def test_equal_distance_ties_break_by_code_deterministically():
    a, b = s(code="200"), s(code="100")
    assert [o.shelter.code for o in decide([a, b], [M], PICK, T).options] == ["100", "200"]
    assert [o.shelter.code for o in decide([b, a], [M], PICK, T).options] == ["100", "200"]


def test_never_more_than_five_options():
    many = [s(code=f"{i:03d}", lat=28.651 + i * 0.001) for i in range(20)]
    assert len(decide(many, [M], PICK, T).options) == 5


def test_latest_night_is_the_newest_report_filed_by_the_cut_off():
    old = s(code="1", nights=(NightCount(LAST - timedelta(days=1), 10, datetime(2026, 12, 16, 10, 0, tzinfo=IST)),))
    new = s(code="2", lat=28.70)
    d = decide([old, new], [M], PICK, T)
    assert d.latest_night == LAST
    assert d.options[0].shelter.code == "2"  # fresh room beats nearer stale room


def test_room_only_at_a_shelter_the_group_cannot_use_abstains():
    women = s(name="Anand Vihar -2 (Female)")
    assert decide([women], [M], PICK, T).outcome is Outcome.ABSTAIN
