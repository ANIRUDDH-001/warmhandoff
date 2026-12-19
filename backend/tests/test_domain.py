"""Suitability and ranking rules, using real DUSIB shelter names."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from warmhandoff.domain.ranking import (
    Leg, NightCount, Outcome, ShelterFacts, StraightLineRouter, Tier, decide, evidence,
)
from warmhandoff.domain.suitability import Category, Person, Verdict, assess, labels_from_name
from warmhandoff.ingest.parse import IST

W, M, G, B, T, N = (Person(c) for c in (Category.WOMAN, Category.MAN, Category.GIRL, Category.BOY,
                                         Category.TRANSGENDER, Category.NOT_DISCLOSED))

# ---------- labels ----------


@pytest.mark.parametrize("name,field", [
    ("Community Hall, Regharpura, Karol Bagh (Ladies Shelter)", "women"),
    ("Kabir Basti near Subzi Mandi Police Station (Women) (Rangshala near NS Code 20)", "women"),
    ("Munirka near Masjid Sec.- 4, R. K. Puram (Men)", "men"),
    ("Kali Mandir, Sector - 3 Rohini for Men", "men"),
    ("Kotla Mubarakpur, Ground Floor, De-addiction (Men)", "deaddiction"),
    ("Sarai Kale Khan in Parking, Double Storey at Ground Floor (Recovery Shelter)", "recovery"),
])
def test_labels(name, field):
    assert getattr(labels_from_name(name), field)


@pytest.mark.parametrize("name,field", [
    ("Bangla Sahib for Male", "men"),
    ("Jama Masjid (ii) Male", "men"),
    ("Anand Vihar -2 (Female)", "women"),
    ("Jama Masjid ( iii ) Family", "family"),
    ("Munirka (Family) (Adjoining NS Code No. 94 & 220)", "family"),
])
def test_real_label_variants(name, field):
    assert getattr(labels_from_name(name), field)


def test_female_is_not_male():
    lab = labels_from_name("Anand Vihar -2 (Female)")
    assert lab.women and not lab.men


def test_place_names_are_not_labels():
    lab = labels_from_name("Lady Hardinge Hospital near Gate No.1 (Tent-1) (3 Tents)")
    assert not lab.women and not lab.men


def test_ground_floor_is_not_wheelchair_access():
    s = assess("Kotla Mubarakpur, Ground Floor, De-addiction (Men)", [Person(Category.MAN, wheelchair=True, deaddiction=True)])
    wc = next(c for c in s.checks if c.subject == "Wheelchair access")
    assert wc.verdict is Verdict.UNKNOWN


# ---------- suitability ----------


def test_women_shelter_for_woman_is_yes():
    assert assess("Community Hall, Regharpura, Karol Bagh (Ladies Shelter)", [W]).verdict is Verdict.YES


def test_women_shelter_excludes_men():
    s = assess("Pushta Usmanpur Opp. Jag Pravesh Hospital (Women)", [W, M])
    assert s.verdict is Verdict.NO and s.excluded_reason == "Women-only shelter"


def test_children_at_women_shelter_are_unknown_not_eligible():
    s = assess("Community Hall, Regharpura, Karol Bagh (Ladies Shelter)", [W, G])
    assert s.verdict is Verdict.UNKNOWN
    assert any("Children" in c.subject and c.verdict is Verdict.UNKNOWN for c in s.checks)


def test_unlabelled_shelter_is_unknown_never_yes():
    for group in ([W], [M], [T], [N], [W, B]):
        assert assess("Yamuna Bazar Old Bridge", group).verdict is Verdict.UNKNOWN


def test_men_shelter_excludes_women_and_girls():
    assert assess("Kali Mandir, Sector - 3 Rohini for Men", [W]).verdict is Verdict.NO
    assert assess("Kali Mandir, Sector - 3 Rohini for Men", [M, G]).verdict is Verdict.NO


def test_deaddiction_only_shelter_excluded_unless_needed():
    name = "Community center Parda Bagh (IInd Floor) Drug Addicts (Women)"
    assert assess(name, [W]).verdict is Verdict.NO
    assert assess(name, [Person(Category.WOMAN, deaddiction=True)]).verdict is Verdict.YES


def test_mixed_floor_shelter_is_unknown():
    name = "Delhi Gate (GF)-Handicapped, (FF & SF)-Children Drug Rehabilitation Centre"
    s = assess(name, [Person(Category.MAN, wheelchair=True)])
    assert s.verdict is Verdict.UNKNOWN
    # D-45: a "Handicapped" label is not evidence of step-free access, an accessible toilet or a usable bed.
    wc = next(c for c in s.checks if c.subject == "Wheelchair access")
    assert wc.verdict is Verdict.UNKNOWN and "labelled for disabled people" in wc.reason
    # Children's drug rehabilitation on other floors is not de-addiction support for an adult.
    s = assess(name, [Person(Category.MAN, deaddiction=True)])
    assert next(c for c in s.checks if c.subject == "De-addiction support").verdict is Verdict.UNKNOWN


@pytest.mark.parametrize("name", [
    "Bangla Sahib for Male", "Jama Masjid (ii) Male", "Kali Mandir, Sector - 3 Rohini for Men",
    "Anand Vihar -1 (Male)", "Munirka near Masjid Sec.- 4, R. K. Puram (Men)"])
def test_f4_gender_label_does_not_prove_deaddiction_support(name):
    """F4 (D-44): a men's label alone used to make 'man + wants de-addiction support' a full match."""
    s = assess(name, [Person(Category.MAN, deaddiction=True)])
    assert s.verdict is Verdict.UNKNOWN
    assert {c.subject: c.verdict for c in s.checks} == {"Men": Verdict.YES, "De-addiction support": Verdict.UNKNOWN}
    assert assess(name, [M]).verdict is Verdict.YES  # no requirement beyond gender: unchanged


def test_group_suitability_is_the_conjunction_of_every_member():
    name = "Bangla Sahib for Male"
    assert assess(name, [M, M]).verdict is Verdict.YES
    assert assess(name, [M, Person(Category.MAN, deaddiction=True)]).verdict is Verdict.UNKNOWN
    assert assess(name, [M, W]).verdict is Verdict.NO  # explicit incompatibility wins over everything


def test_labelled_deaddiction_shelter_meets_the_need():
    s = assess("Kotla Mubarakpur, Ground Floor, De-addiction (Men)", [Person(Category.MAN, deaddiction=True)])
    assert s.verdict is Verdict.YES


def test_family_label_supports_parent_with_child():
    assert assess("Munirka (Family) (Adjoining NS Code No. 94 & 220)", [W, B]).verdict is Verdict.YES
    assert assess("Munirka (Family) (Adjoining NS Code No. 94 & 220)", [M]).verdict is Verdict.UNKNOWN


def test_empty_group_rejected():
    with pytest.raises(ValueError):
        assess("x", [])


# ---------- evidence and ranking ----------

T0 = datetime(2026, 12, 17, 23, 0, tzinfo=IST)
LAST = date(2026, 12, 16)
PICKUP = (28.6500, 77.2300)


def shelter(code, name, cap, counts, lat=28.651, lng=77.231, filed_late=False):
    nights = []
    for i, c in enumerate(counts):
        d = LAST - timedelta(days=len(counts) - 1 - i)
        at = datetime(d.year, d.month, d.day, 23, 30, tzinfo=IST) + timedelta(hours=12)
        if filed_late and i == len(counts) - 1:
            at = T0 + timedelta(hours=1)  # filed after the decision: must be invisible
        nights.append(NightCount(d, c, at if c is not None else None))
    return ShelterFacts(code, name, "rcc", cap, lat, lng, tuple(nights))


def test_tiers():
    a = shelter("1", "x", 50, [10, 12])
    b = shelter("2", "x", 50, [10, None])
    c = shelter("3", "x", 50, [None, None])
    assert evidence(a, LAST, T0, 1).tier is Tier.A
    assert evidence(b, LAST, T0, 1).tier is Tier.B
    assert evidence(c, LAST, T0, 1).tier is Tier.C


def test_reports_after_decision_time_are_ignored():
    s = shelter("1", "x", 50, [10, 12], filed_late=True)
    ev = evidence(s, LAST, T0, 1)
    assert ev.tier is Tier.B and ev.last_count == 10


def test_group_size_counts_for_room():
    s = shelter("1", "x", 50, [48])
    assert evidence(s, LAST, T0, 2).had_room is True
    assert evidence(s, LAST, T0, 3).had_room is False


def test_recommend_when_labelled_and_reported():
    women = shelter("018", "Community Hall, Regharpura, Karol Bagh (Ladies Shelter)", 110, [20, 13], lat=28.652)
    d = decide([women], [W], PICKUP, T0)
    assert d.outcome is Outcome.RECOMMEND and d.options[0].shelter.code == "018"


def test_confirm_first_when_suitability_unknown():
    d = decide([shelter("098", "Yamuna Bazar Old Bridge", 60, [20, 25])], [W], PICKUP, T0)
    assert d.outcome is Outcome.CONFIRM_FIRST


def test_abstain_when_no_recent_reports():
    d = decide([shelter("094", "Munirka (Ladies Shelter)", 50, [None, None])], [W], PICKUP, T0)
    assert d.outcome is Outcome.ABSTAIN
    assert d.options[0].evidence.tier is Tier.C


def test_abstain_when_all_full():
    d = decide([shelter("054", "Delhi Gate (Ladies Shelter)", 50, [66, 66])], [W], PICKUP, T0)
    assert d.outcome is Outcome.ABSTAIN


def test_reported_with_room_beats_nearer_silent():
    near_silent = shelter("1", "Near (Ladies Shelter)", 50, [None, None], lat=28.6501)
    far_reported = shelter("2", "Far (Ladies Shelter)", 50, [10, 10], lat=28.69)
    d = decide([near_silent, far_reported], [W], PICKUP, T0)
    assert [o.shelter.code for o in d.options] == ["2", "1"]


def test_silent_last_night_never_recommended():
    # Munirka 094 pattern: reported 16/50 on the 15th, nothing on the 16th, while
    # other shelters did report on the 16th.
    munirka = shelter("094", "Munirka near Masjid Sec.- 4, R. K. Puram (Ladies)", 50, [16, None])
    other_full = shelter("054", "Delhi Gate (Ladies Shelter)", 50, [66, 66], lat=28.66)
    d = decide([munirka, other_full], [W], PICKUP, T0)
    assert d.outcome is Outcome.ABSTAIN
    assert d.options[0].shelter.code == "094"  # still first to phone


def test_full_shelters_nearby_do_not_crowd_out_room_further_away():
    tents = [shelter(f"t{i}", f"Hospital tent {i}", 20, [20, 20], lat=28.6501 + i / 10000) for i in range(9)]
    room = shelter("r", "Far building", 100, [30, 30], lat=28.68)
    d = decide(tents + [room], [W], PICKUP, T0)
    assert d.options[0].shelter.code == "r"
    assert d.outcome is Outcome.CONFIRM_FIRST


def test_stale_snapshot_abstains():
    s = shelter("018", "Community Hall, Regharpura, Karol Bagh (Ladies Shelter)", 110, [20, 13])
    later = T0 + timedelta(days=4)
    d = decide([s], [W], PICKUP, later)
    assert d.outcome is Outcome.ABSTAIN
    assert any("too old" in n for n in d.notes)


def test_excluded_shelters_are_listed_with_reason():
    d = decide([shelter("202", "Pushta Usmanpur (Women)", 50, [10, 10])], [M], PICKUP, T0)
    assert not d.options and d.set_aside[0].reason == "Women-only shelter"
    assert d.outcome is Outcome.ABSTAIN


def test_shelters_without_coordinates_are_reported_not_dropped():
    s = shelter("5", "x (Ladies Shelter)", 50, [10, 10], lat=None, lng=None)
    d = decide([s], [W], PICKUP, T0)
    assert d.no_location[0].code == "5"


def test_router_failure_falls_back_to_estimate():
    class Broken:
        def legs(self, o, ds):
            raise TimeoutError

    d = decide([shelter("1", "x (Ladies Shelter)", 50, [1, 1])], [W], PICKUP, T0, router=Broken())
    assert d.routing == "estimate"


def test_partial_router_result_is_mixed():
    class Half:
        def legs(self, o, ds):
            return [Leg(1000, 120, "road")] + [None] * (len(ds) - 1)

    shelters = [shelter(str(i), "x (Ladies Shelter)", 50, [1, 1], lat=28.651 + i / 1000) for i in range(3)]
    assert decide(shelters, [W], PICKUP, T0, router=Half()).routing == "mixed"

    class Truncated:
        def legs(self, o, ds):
            return [Leg(1000, 120, "road")]

    decision = decide(shelters, [W], PICKUP, T0, router=Truncated())
    assert decision.routing == "mixed"
    assert {o.shelter.code for o in decision.options} == {s.code for s in shelters}


def test_naive_time_rejected():
    with pytest.raises(ValueError):
        decide([], [W], PICKUP, datetime(2026, 12, 17))


def test_deterministic():
    shelters = [shelter(str(i), "x (Ladies Shelter)", 50, [i, i], lat=28.651 + i / 500) for i in range(12)]
    a = decide(shelters, [W], PICKUP, T0)
    b = decide(list(reversed(shelters)), [W], PICKUP, T0)
    assert [o.shelter.code for o in a.options] == [o.shelter.code for o in b.options]
    assert StraightLineRouter().legs(PICKUP, [PICKUP])[0].meters == 0


# ---------- group-aware hybrid (suit_tolerance_m) ----------

MEN_FAR = shelter("500", "Kali Mandir, Sector - 3 Rohini for Men", 60, [20, 20], lat=28.660)  # ~1.1 km, labelled
PLAIN_NEAR = shelter("501", "Yamuna Bazar Old Bridge", 60, [20, 20], lat=28.652)  # ~0.2 km, unlabelled


def test_original_ranking_prefers_the_labelled_shelter_however_far():
    d = decide([MEN_FAR, PLAIN_NEAR], [M], PICKUP, T0)
    assert d.options[0].shelter.code == "500" and d.outcome is Outcome.RECOMMEND


def test_hybrid_prefers_labelled_shelter_only_within_tolerance():
    near = decide([MEN_FAR, PLAIN_NEAR], [M], PICKUP, T0, suit_tolerance_m=500)
    assert near.options[0].shelter.code == "501" and near.outcome is Outcome.CONFIRM_FIRST
    wide = decide([MEN_FAR, PLAIN_NEAR], [M], PICKUP, T0, suit_tolerance_m=1000)
    assert wide.options[0].shelter.code == "500" and wide.outcome is Outcome.RECOMMEND


def test_hybrid_leaves_groups_with_specific_requirements_unchanged():
    women_far = shelter("018", "Community Hall, Regharpura, Karol Bagh (Ladies Shelter)", 110, [20, 13], lat=28.690)
    groups = ([W], [W, G], [Person(Category.MAN, wheelchair=True)], [Person(Category.MAN, deaddiction=True)], [T], [N], [M, W])
    for group in groups:
        base = decide([women_far, PLAIN_NEAR, MEN_FAR], group, PICKUP, T0)
        assert decide([women_far, PLAIN_NEAR, MEN_FAR], group, PICKUP, T0, suit_tolerance_m=500) == base, group


def test_hybrid_never_puts_weaker_evidence_first():
    silent_men = shelter("502", "Munirka near Masjid Sec.- 4, R. K. Puram (Men)", 60, [None, None], lat=28.6505)
    d = decide([silent_men, PLAIN_NEAR], [M], PICKUP, T0, suit_tolerance_m=2000)
    assert d.options[0].shelter.code == "501"


def test_nearer_unverified_shelters_are_listed_separately():
    roomy = [shelter(f"6{i}", "Yamuna Bazar Old Bridge", 60, [20, 20], lat=28.660 + i * 0.002) for i in range(5)]
    silent = shelter("700", "Yamuna Bazar Old Bridge", 60, [None, None], lat=28.6505)
    old = shelter("701", "Yamuna Bazar Old Bridge", 60, [20, None], lat=28.651)
    d = decide(roomy + [silent, old], [M], PICKUP, T0, suit_tolerance_m=1000)
    assert {o.shelter.code for o in d.options} == {f"6{i}" for i in range(5)}
    assert [a.shelter.code for a in d.unverified_nearby] == ["700", "701"]


@pytest.mark.parametrize("lat,lng", [
    (77.231, 28.651),            # swapped, the classic DUSIB detail-page error
    (0.0, 0.0),                  # placeholder zeros
    (28.651, 79.5),              # inside India, outside Delhi
    (float("nan"), 77.231),
    (28.651, float("inf")),
    (None, 77.231),
])
def test_out_of_delhi_or_non_finite_coordinates_are_never_ranked(lat, lng):
    """F-10: ranking does not trust the pipeline to have nulled bad coordinates. A shelter it cannot place in
    Delhi is listed as having no location, never ranked on a bogus distance."""
    good = shelter("1", "Good", 50, [10, 12])
    bad = shelter("2", "Bad", 50, [10, 12], lat=lat, lng=lng)
    d = decide([good, bad], [Person(Category.MAN)], PICKUP, T0)
    assert [o.shelter.code for o in d.options] == ["1"]
    assert [s.code for s in d.no_location] == ["2"]


def test_delhi_bounds_include_the_edges():
    edge = shelter("1", "Edge", 50, [10, 12], lat=28.95, lng=77.40)
    d = decide([edge], [Person(Category.MAN)], (28.90, 77.35), T0)
    assert [o.shelter.code for o in d.options] == ["1"]


@pytest.mark.parametrize("name", [
    "Community Hall (Men) (Women)",            # both genders in labels
    "Night Shelter for Men and Women",
    "Sarai Kale Khan (GF)-Men, (FF)-Family",   # gender label on one floor of a mixed-floor shelter
    "Rajghat (GF)-Women, (FF & SF)-Others",
])
def test_conflicting_or_floor_scoped_gender_labels_exclude_no_one(name):
    """F-15: when a name does not make clear who is served where, the answer is unknown, never an exclusion."""
    for cat in (Category.WOMAN, Category.MAN, Category.GIRL):
        s = assess(name, [Person(cat)])
        assert s.verdict is Verdict.UNKNOWN, (name, cat, s)


def test_single_gender_labels_still_exclude():
    assert assess("Yamuna Pushta (Women)", [Person(Category.MAN)]).verdict is Verdict.NO
    assert assess("Nizamuddin (Men)", [Person(Category.WOMAN)]).verdict is Verdict.NO
