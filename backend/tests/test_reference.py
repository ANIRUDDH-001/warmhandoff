"""The independent reference evaluator and production, both judged against the hand-written golden table.

The golden table (eval/golden_suitability.csv) was written by reading each shelter name against the
design spec, not by running either implementation.
"""

from __future__ import annotations

import pytest
from golden import golden, parse_group
from reference import RefNight, classify, ref_group, ref_outcome, ref_room_last_night

from warmhandoff.domain.suitability import Category, Person, assess

ROWS = golden()


def prod(name, grp):
    return assess(name, [Person(Category(p.category), wheelchair=p.wheelchair, deaddiction=p.deaddiction)
                         for p in grp]).verdict.value


@pytest.mark.parametrize("row", ROWS, ids=lambda r: f"{r.group}@{r.name[:30]}")
def test_reference_stays_inside_the_golden_answer(row):
    got = ref_group(row.name, parse_group(row.group))
    assert got and got <= row.acceptable, (sorted(got), row.why)


# Divergences from the spec that are known, reported in docs/REFERENCE_EVAL.md, and left for the team to
# decide because fixing them changes outcomes (D-42). Any other divergence fails.
KNOWN = {
    ("Bangla Sahib for Male", "man:deaddiction"): "unsafe",  # F4: says "suits" though support is unstated
}


@pytest.mark.parametrize("row", ROWS, ids=lambda r: f"{r.group}@{r.name[:30]}")
def test_production_divergences_are_only_known_or_conservative(row):
    got = classify(prod(row.name, parse_group(row.group)), row.acceptable)
    assert got in (None, "conservative", KNOWN.get((row.name, row.group))), row.why


def test_golden_table_covers_adversarial_cases():
    assert sum("adversarial" in r.why for r in ROWS) >= 15


def test_group_parser():
    assert [p.category for p in parse_group("man+woman+child")] == ["man", "woman", "child"]
    assert [p.category for p in parse_group("2men")] == ["man", "man"]
    assert parse_group("man:wheelchair")[0].wheelchair


# ---------- reference outcome rules (D-25), hand-written expectations ----------

Y, U, N = frozenset({"yes"}), frozenset({"unknown"}), frozenset({"no"})


@pytest.mark.parametrize("cands,expected", [
    ([], {"abstain"}),
    ([(Y, False), (U, False)], {"abstain"}),
    ([(N, True)], {"abstain"}),                      # room only where the group can't go
    ([(U, True), (Y, False)], {"confirm_first"}),
    ([(U, True), (Y, True)], {"recommend"}),
    ([(frozenset({"no", "unknown"}), True)], {"confirm_first", "abstain"}),
    ([(frozenset({"yes", "unknown"}), True)], {"recommend", "confirm_first"}),
])
def test_reference_outcome(cands, expected):
    assert ref_outcome(cands) == expected


def test_reference_room_boundaries():
    from datetime import date, datetime, timedelta, timezone
    ist = timezone(timedelta(hours=5, minutes=30))
    cut = datetime(2026, 12, 17, 23, 0, tzinfo=ist)
    night = date(2026, 12, 16)

    def room(count, cap, size=1, filed=cut):
        return ref_room_last_night([RefNight(night, count, filed)], cap, night, cut, size)
    assert room(49, 50) and not room(50, 50)              # exactly full has no room
    assert room(48, 50, size=2) and not room(49, 50, size=2)
    assert not room(55, 50)                              # over capacity
    assert not room(0, 0) and not room(0, None)          # no usable capacity
    assert room(10, 50, filed=cut) and not room(10, 50, filed=cut + timedelta(seconds=1))
