"""Replay harness: the time cut-off hides the future, truth stays three-way, the frozen dataset loads."""
import random
from dataclasses import replace
from datetime import date, datetime

import replay as rp
from warmhandoff.domain.ranking import IST, NightCount, ShelterFacts

SHELTERS, IDS = rp.load()
CASES = rp.make_cases(SHELTERS)


def _shift_future(shelters, cutoff):
    """Rewrite every cell filed after the cut-off (as if the future had gone differently)."""
    out = []
    for s in shelters:
        nights = tuple(NightCount(n.observed_night, (0 if n.count else s.capacity + 9), n.reported_at)
                       if n.reported_at is not None and n.reported_at > cutoff else n for n in s.nights)
        out.append(replace(s, nights=nights))
    return out


def test_frozen_dataset_loads_and_cases_are_deterministic():
    assert len(SHELTERS) == 382 and len(IDS) == 2
    assert [c.id for c in rp.make_cases(SHELTERS)] == [c.id for c in CASES]
    assert len({c.night for c in CASES}) == 6 and CASES[0].night == date(2026, 12, 11)


def test_known_at_blanks_cells_filed_after_the_cutoff():
    cut = datetime(2026, 12, 15, 23, 0, tzinfo=IST)
    for s in rp.known_at(SHELTERS, cut):
        for n in s.nights:
            assert n.count is None or n.reported_at <= cut
    # the night being decided is never visible: it is filed the next day
    assert all(n.count is None for s in rp.known_at(SHELTERS, cut) for n in s.nights
               if n.observed_night >= date(2026, 12, 15))


def test_changing_the_future_never_changes_any_decision():
    """Metamorphic leakage test: rewrite everything filed after each cut-off; every method's picks must be identical."""
    rng = random.Random(7)
    for case in rng.sample(CASES, 60):
        a_facts = rp.known_at(SHELTERS, case.cutoff)
        future = _shift_future(SHELTERS, case.cutoff)
        b_facts = rp.known_at(future, case.cutoff)
        # also feed the un-blanked future straight to decide(): its own reported_at filter must ignore it
        for name, fn in rp.METHODS.items():
            pa = fn(rp.candidates(a_facts, case), case, a_facts)
            pb = fn(rp.candidates(b_facts, case), case, b_facts)
            assert pa == pb, (case.id, name)
        for tol in (None, 500, 2000):  # decide()'s own reported_at filter must ignore the un-blanked future
            assert rp.policy(tol)(None, case, future) == rp.policy(tol)(None, case, a_facts), (case.id, tol)


def test_truth_is_three_way_and_silent_is_never_room():
    s = ShelterFacts("X", "Test", "tent", 10, 28.6, 77.2, (
        NightCount(date(2026, 12, 14), 9, datetime(2026, 12, 15, 10, tzinfo=IST)),
        NightCount(date(2026, 12, 15), None, None),
        NightCount(date(2026, 12, 16), 10, datetime(2026, 12, 17, 10, tzinfo=IST))))
    assert rp.truth(s, date(2026, 12, 14), 1) == "room"
    assert rp.truth(s, date(2026, 12, 14), 2) == "full"
    assert rp.truth(s, date(2026, 12, 15), 1) == "silent"
    assert rp.truth(s, date(2026, 12, 16), 1) == "full"
    assert rp.truth(s, date(2026, 12, 13), 1) == "silent"


def test_baselines_share_the_candidate_set_and_never_pick_unsuitable():
    rows = rp.replay(SHELTERS, CASES[:90])
    assert rp.violations(rows) == 0
    for cid in {r.case.id for r in rows}:
        tops = {r.method: set(r.pick.codes) for r in rows if r.case.id == cid}
        assert all(len(v) <= rp.TOP for v in tops.values())


def test_labelling_sheets_still_point_at_the_same_cases():
    import csv
    cases, rows = rp.label_set(SHELTERS)
    chosen = rp.pick_label_cases(cases, rows)
    for who, idx in rp.SHEETS.items():
        with (rp.LABELS / f"sheet_{who}.csv").open(encoding="utf-8") as f:
            assert [r["case_id"] for r in csv.DictReader(f)] == [chosen[i].id for i in idx]


def test_dev_and_test_cases_do_not_share_nights_or_pickups():
    dev_n, test_n = rp.split_nights(SHELTERS)
    assert not set(dev_n) & set(test_n)
    dev = rp.make_cases(SHELTERS, rp.SEED, dev_n)
    test = rp.make_cases(SHELTERS, rp.TEST_SEED, test_n)
    random_pickups = lambda cs: {c.pickup for c in cs if c.place.startswith("point")}  # noqa: E731
    assert not random_pickups(dev) & random_pickups(test)
