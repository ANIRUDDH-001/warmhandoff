"""Historical replay of WarmHandoff's ranking against simple baselines, without leakage.

A case is (night D, pickup point, fictional group). The decision is made at 23:00 IST on D using only
report cells whose ``reported_at`` is at or before that time. Truth is night D's own count, filed the
next day: "room" (capacity - count >= group size), "full", or "silent" (no report). Silent is never
folded into room or full and always stays in the denominator.

All methods see the same facts, the same hard suitability filter (verdict != no) and the same
candidate set (located, within 12 km straight line). Distances are straight-line for every method:
the bulk replay makes no paid routing calls, so "nearest by drive" is not a separate baseline.

Usage (from backend/):
    uv run python eval/replay.py run      # replay all cases, write ../docs/RESULTS.md
    uv run python eval/replay.py labels   # write the blind labelling sheets (refuses to overwrite)
    uv run python eval/replay.py score    # score filled sheets against each other, the app and truth
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from warmhandoff.domain.ranking import (
    IST, MAX_STRAIGHT_M, NightCount, ShelterFacts, Tier, decide, evidence, haversine_m, is_general,
    latest_reported_night,
)
from warmhandoff.domain.suitability import Category, Person, Verdict, assess

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
LABELS = HERE / "labelling"
RESULTS = HERE.parent.parent / "docs" / "RESULTS.md"
SEED = 2026
TEST_SEED = 2027
DECISION_HOUR = 23
TOP = 5

# Fictional groups, weighted roughly like the referrals a night-rescue team handles (mostly single men).
GROUPS: list[tuple[str, tuple[Person, ...], int]] = [
    ("1 man", (Person(Category.MAN),), 40),
    ("1 woman", (Person(Category.WOMAN),), 15),
    ("woman + child", (Person(Category.WOMAN), Person(Category.CHILD)), 10),
    ("family of 4", (Person(Category.MAN), Person(Category.WOMAN), Person(Category.BOY), Person(Category.GIRL)), 8),
    ("man who uses a wheelchair", (Person(Category.MAN, wheelchair=True),), 8),
    ("man wanting de-addiction support", (Person(Category.MAN, deaddiction=True),), 7),
    ("transgender person", (Person(Category.TRANSGENDER),), 6),
    ("2 men", (Person(Category.MAN), Person(Category.MAN)), 6),
]
LANDMARKS = [
    ("Kashmere Gate ISBT", 28.6676, 77.2283),
    ("New Delhi Railway Station", 28.643, 77.2194),
    ("Jama Masjid", 28.6507, 77.2334),
    ("AIIMS", 28.5672, 77.21),
    ("Nizamuddin Station", 28.5888, 77.2536),
]
RANDOM_PICKUPS = 35
GROUPS_PER_PICKUP_NIGHT = 3


# ---------- data ----------

def load(paths: list[Path] | None = None) -> tuple[list[ShelterFacts], list[str]]:
    """Merge sanitised snapshots by (shelter, night). Later fetches add late reports; a cell that a later
    page no longer shows (sliding 7-night window) is kept from the earlier fetch, never retracted."""
    paths = sorted(paths or DATA.glob("*.json"))
    meta: dict[str, dict] = {}
    cells: dict[str, dict[str, dict]] = {}
    ids = []
    for p in paths:
        snap = json.loads(p.read_text(encoding="utf-8"))
        ids.append(snap["snapshot_id"])
        for s in snap["shelters"]:
            meta[s["code"]] = s
            mine = cells.setdefault(s["code"], {})
            for n in s["nights"]:
                if n["count"] is None and n["night"] in mine:
                    continue
                mine[n["night"]] = n
    out = []
    for code, s in sorted(meta.items()):
        nights = tuple(
            NightCount(date.fromisoformat(k), n["count"],
                       datetime.fromisoformat(n["reported_at"]) if n["reported_at"] else None)
            for k, n in sorted(cells[code].items()))
        out.append(ShelterFacts(code, s["name"], s["type"], s["capacity"], s["lat"], s["lng"], nights))
    return out, ids


def known_at(shelters: list[ShelterFacts], cutoff: datetime) -> list[ShelterFacts]:
    """The leakage guard: blank every cell filed after ``cutoff``."""
    return [ShelterFacts(s.code, s.name, s.shelter_type, s.capacity, s.lat, s.lng,
                         tuple(n if n.reported_at is not None and n.reported_at <= cutoff
                               else NightCount(n.observed_night, None, None) for n in s.nights))
            for s in shelters]


def truth(s: ShelterFacts, night: date, size: int) -> str:
    n = next((n for n in s.nights if n.observed_night == night), None)
    if n is None or n.count is None:
        return "silent"
    return "room" if s.capacity - n.count >= size else "full"


# ---------- cases ----------

@dataclass(frozen=True)
class Case:
    id: str
    night: date
    pickup: tuple[float, float]
    place: str
    group_name: str
    group: tuple[Person, ...]

    @property
    def cutoff(self) -> datetime:
        return datetime.combine(self.night, time(DECISION_HOUR), IST)


def target_nights(shelters: list[ShelterFacts]) -> list[date]:
    """Nights with at least one earlier reported night (evidence) and their own reports (truth)."""
    nights = sorted({n.observed_night for s in shelters for n in s.nights if n.count is not None})
    return nights[1:]


def split_nights(shelters: list[ShelterFacts]) -> tuple[list[date], list[date]]:
    nights = target_nights(shelters)
    half = len(nights) // 2
    return nights[:half], nights[half:]


def make_cases(shelters: list[ShelterFacts], seed: int = SEED, nights: list[date] | None = None) -> list[Case]:
    rng = random.Random(seed)
    located = [s for s in shelters if s.lat is not None]
    pickups = [(name, (lat, lng)) for name, lat, lng in LANDMARKS]
    for i in range(RANDOM_PICKUPS):
        s = rng.choice(located)
        dist_km, bearing = rng.uniform(0.5, 4.0), math.radians(rng.uniform(0, 360))
        lat = s.lat + dist_km / 111.0 * math.cos(bearing)
        lng = s.lng + dist_km / (111.0 * math.cos(math.radians(s.lat))) * math.sin(bearing)
        pickups.append((f"point P{i + 1:02d}", (round(lat, 3), round(lng, 3))))
    names = [g[0] for g in GROUPS]
    weights = [g[2] for g in GROUPS]
    by_name = {g[0]: g[1] for g in GROUPS}
    cases = []
    for night in (nights if nights is not None else target_nights(shelters)):
        for place, pt in pickups:
            for g in rng.choices(names, weights, k=GROUPS_PER_PICKUP_NIGHT):
                cases.append(Case(f"C{len(cases) + 1:04d}", night, pt, place, g, by_name[g]))
    return cases


# ---------- methods ----------
#
# Every method sees the same facts, the same suitability filter and the same 12 km candidate set.
# Policies run the real ``decide()``; baselines only reorder the candidates and never abstain.

@dataclass(frozen=True)
class Cand:
    shelter: ShelterFacts
    verdict: Verdict
    dist_m: float
    had_room: bool | None
    last_night: date | None
    tier_a_room: bool  # last night's report showed spare beds for the group


def candidates(facts: list[ShelterFacts], case: Case) -> list[Cand]:
    size = len(case.group)
    latest = latest_reported_night(facts, case.cutoff)
    out = []
    for s in facts:
        su = assess(s.name, list(case.group))
        if su.verdict is Verdict.NO or s.lat is None or s.lng is None:
            continue
        d = haversine_m(case.pickup, (s.lat, s.lng))
        if d > MAX_STRAIGHT_M:
            continue
        ev = evidence(s, latest, case.cutoff, size)
        out.append(Cand(s, su.verdict, d, ev.had_room, ev.last_night, ev.tier is Tier.A and ev.had_room is True))
    return out


@dataclass(frozen=True)
class Pick:
    codes: tuple[str, ...]  # contact order, at most TOP
    outcome: str  # "recommend", "confirm_first", "abstain"; baselines always "send"
    unverified: tuple[str, ...] = ()  # nearer shelters with no report showing spare beds last night


def _baseline(key):
    def fn(cands, case, facts):
        return Pick(tuple(c.shelter.code for c in sorted(cands, key=key)[:TOP]), "send")
    return fn


def policy(tolerance_m: float | None):
    def fn(cands, case, facts):
        d = decide(facts, list(case.group), case.pickup, case.cutoff, suit_tolerance_m=tolerance_m)
        return Pick(tuple(o.shelter.code for o in d.options), d.outcome.value,
                    tuple(a.shelter.code for a in d.unverified_nearby))
    return fn


BASELINES = {
    "Nearest suitable": _baseline(lambda c: (c.dist_m, c.shelter.code)),
    "Nearest with spare beds (any age)": _baseline(lambda c: (c.had_room is not True, c.dist_m, c.shelter.code)),
    "Freshest with spare beds": _baseline(lambda c: (c.had_room is not True,
                                                     -(c.last_night.toordinal() if c.last_night else 0),
                                                     c.dist_m, c.shelter.code)),
}
CURRENT = "Current ranking"
THRESHOLDS_KM = (0.5, 1.0, 2.0)
POLICIES = {CURRENT: policy(None), **{f"Hybrid {t:g} km": policy(t * 1000) for t in THRESHOLDS_KM}}
METHODS = {**BASELINES, **POLICIES}


# ---------- replay ----------

@dataclass(frozen=True)
class Row:
    case: Case
    method: str
    pick: Pick
    top_truth: str | None  # that night's report for the first contact: spare / full / silent
    top_verdict: Verdict | None
    top_evidence: bool | None  # last night's report showed spare beds for the group
    top_km: float | None
    added_km: float | None
    first_spare: int | None  # 1-based position of the first contact whose report showed spare beds
    nearest_truth: str | None
    unverified_truths: tuple[str, ...]


def replay(shelters: list[ShelterFacts], cases: list[Case], methods: dict | None = None) -> list[Row]:
    methods = methods or METHODS
    rows = []
    by_code = {s.code: s for s in shelters}
    for case in cases:
        facts = known_at(shelters, case.cutoff)
        cands = candidates(facts, case)
        info = {c.shelter.code: c for c in cands}
        size = len(case.group)
        near = min(cands, key=lambda c: (c.dist_m, c.shelter.code), default=None)
        near_truth = truth(by_code[near.shelter.code], case.night, size) if near else None
        for name, fn in methods.items():
            pick = fn(cands, case, facts)
            truths = [truth(by_code[c], case.night, size) for c in pick.codes]
            top = info[pick.codes[0]] if pick.codes else None
            rows.append(Row(
                case, name, pick, truths[0] if truths else None,
                top.verdict if top else None, top.tier_a_room if top else None,
                top.dist_m / 1000 if top else None,
                (top.dist_m - near.dist_m) / 1000 if top else None,
                next((i + 1 for i, t in enumerate(truths) if t == "room"), None), near_truth,
                tuple(truth(by_code[c], case.night, size) for c in pick.unverified)))
    return rows


# ---------- metrics and the pre-registered rules ----------

@dataclass(frozen=True)
class Metrics:
    n: int
    abstain: float
    evidence: float  # first contact's report for last night showed spare beds
    spare: float  # first contact's report for that night showed spare beds (not acceptance)
    full: float
    silent: float
    unknown_suit: float  # first contact's label doesn't say whether it suits everyone
    within5: float
    med_km: float
    med_added: float
    p90_added: float
    unverified_shown: float  # mean nearer unverified alternatives listed
    unverified_spare: float  # share of those whose report for that night showed spare beds


def _q(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float("nan")


def metrics(rows: list[Row]) -> Metrics:
    rs = [r for r in rows if r.top_truth is not None]
    n = len(rs)
    if n == 0:
        nan = float("nan")
        return Metrics(0, *([nan] * 12))
    c = Counter(r.top_truth for r in rs)
    unv = [t for r in rs for t in r.unverified_truths]
    return Metrics(
        n, sum(r.pick.outcome == "abstain" for r in rs) / n, sum(bool(r.top_evidence) for r in rs) / n,
        c["room"] / n, c["full"] / n, c["silent"] / n,
        sum(r.top_verdict is Verdict.UNKNOWN for r in rs) / n,
        sum(r.first_spare is not None for r in rs) / n,
        statistics.median(r.top_km for r in rs), statistics.median(r.added_km for r in rs), _q([r.added_km for r in rs], 0.9),
        len(unv) / n, (sum(t == "room" for t in unv) / len(unv)) if unv else float("nan"))


def violations(rows: list[Row]) -> int:
    """First contact ruled out by its label, or an unknown-suitability shelter recommended outright."""
    return sum(r.top_verdict is Verdict.NO or (r.top_verdict is Verdict.UNKNOWN and r.pick.outcome == "recommend")
               for r in rows)


PP = 0.005  # half a percentage point


def select_threshold(dev: list[Row]) -> tuple[str | None, list[str]]:
    """Selection rule, fixed before the dev run. A threshold is eligible if, on dev cases, its
    full rate is at most current + 0.5 pp and it has no suitability violations. Among eligible thresholds, take
    the highest spare-beds rate; within 0.5 pp of that, prefer the lowest unknown-suitability share, then the
    lowest median added distance."""
    cur = metrics([r for r in dev if r.method == CURRENT])
    log, eligible = [], []
    for name in POLICIES:
        if name == CURRENT:
            continue
        rs = [r for r in dev if r.method == name]
        m = metrics(rs)
        ok = m.full <= cur.full + PP and violations(rs) == 0
        log.append(f"{name}: full {m.full:.1%} vs current {cur.full:.1%}, violations {violations(rs)} -> {'eligible' if ok else 'not eligible'}")
        if ok:
            eligible.append((name, m))
    if not eligible:
        return None, log
    best = max(m.spare for _, m in eligible)
    close = [(n, m) for n, m in eligible if m.spare >= best - PP]
    choice = min(close, key=lambda x: (x[1].unknown_suit, x[1].med_added))[0]
    log.append(f"best spare-beds rate {best:.1%}; within 0.5 pp: {', '.join(n for n, _ in close)}; chosen: {choice}")
    return choice, log


def adopt(test: list[Row], chosen: str) -> tuple[bool, list[str]]:
    """Adoption rule, fixed before the test run. On untouched test cases, compared with the
    current ranking: spare-beds rate not lower by more than 0.5 pp, full and no-report rates not higher by more
    than 0.5 pp, abstention not higher by more than 0.5 pp, median added distance at least 0.5 km lower, no
    suitability violations, and identical picks for every group with specific requirements."""
    cur = metrics([r for r in test if r.method == CURRENT])
    hyb_rows = [r for r in test if r.method == chosen]
    hyb = metrics(hyb_rows)
    cur_specific = {r.case.id: r.pick for r in test if r.method == CURRENT and not is_general(r.case.group)}
    hyb_specific = {r.case.id: r.pick for r in hyb_rows if not is_general(r.case.group)}
    checks = [
        ("spare-beds rate not lower by > 0.5 pp", hyb.spare >= cur.spare - PP, f"{hyb.spare:.1%} vs {cur.spare:.1%}"),
        ("full rate not higher by > 0.5 pp", hyb.full <= cur.full + PP, f"{hyb.full:.1%} vs {cur.full:.1%}"),
        ("no-report rate not higher by > 0.5 pp", hyb.silent <= cur.silent + PP, f"{hyb.silent:.1%} vs {cur.silent:.1%}"),
        ("abstention not higher by > 0.5 pp", hyb.abstain <= cur.abstain + PP, f"{hyb.abstain:.1%} vs {cur.abstain:.1%}"),
        ("median added distance ≥ 0.5 km lower", hyb.med_added <= cur.med_added - 0.5,
         f"{hyb.med_added:.2f} km vs {cur.med_added:.2f} km"),
        ("no suitability violations", violations(hyb_rows) == 0, f"{violations(hyb_rows)}"),
        ("specific-requirement groups unchanged", hyb_specific == cur_specific,
         f"{sum(hyb_specific[k] != cur_specific[k] for k in cur_specific)} of {len(cur_specific)} differ"),
    ]
    return all(ok for _, ok, _ in checks), [f"{'PASS' if ok else 'FAIL'}: {name} ({detail})" for name, ok, detail in checks]


# ---------- report ----------

def pct(n: int, d: int) -> str:
    return "–" if d == 0 else f"{100 * n / d:.1f}%"


def f1(x: float) -> str:
    return "–" if x != x else f"{100 * x:.1f}%"


def km(x: float) -> str:
    return "–" if x != x else f"{x:.2f}"


HEAD = ("| {label} | n | Abstain | Last night's report showed spare beds | That night's report: spare beds | …full | …no report "
        "| Suitability unknown (call first) | Spare beds within first 5 | Median km | Median added km | P90 added km "
        "| Nearer unverified listed (mean) | …of which that night's report showed spare beds |")


def mtable(groups: list[tuple[str, list[Row]]], label: str) -> list[str]:
    out = [HEAD.format(label=label), "|---" * 14 + "|"]
    for name, rs in groups:
        m = metrics(rs)
        out.append(f"| {name} | {m.n} | {f1(m.abstain)} | {f1(m.evidence)} | {f1(m.spare)} | {f1(m.full)} | {f1(m.silent)} "
                   f"| {f1(m.unknown_suit)} | {f1(m.within5)} | {km(m.med_km)} | {km(m.med_added)} | {km(m.p90_added)} "
                   f"| {m.unverified_shown:.2f} | {f1(m.unverified_spare)} |")
    return out


def by_group(rows: list[Row], methods: list[str]) -> list[str]:
    out = []
    for gname, _, _ in GROUPS:
        out += [f"#### {gname}", "", *mtable([(m, [r for r in rows if r.method == m and r.case.group_name == gname])
                                               for m in methods], "Policy"), ""]
    return out


def report(dev: list[Row], test: list[Row], dev_cases: list[Case], test_cases: list[Case], snapshot_ids: list[str],
           chosen: str | None, sel_log: list[str], adopted: bool | None, adopt_log: list[str]) -> str:
    dn, tn = sorted({c.night for c in dev_cases}), sorted({c.night for c in test_cases})
    general = lambda rs: [r for r in rs if is_general(r.case.group)]  # noqa: E731
    specific = lambda rs: [r for r in rs if not is_general(r.case.group)]  # noqa: E731
    pol = list(POLICIES)
    L = [
        "# Results: historical replay",
        "",
        f"Generated by `backend/eval/replay.py run` from snapshots {', '.join(f'`{i}`' for i in snapshot_ids)}.",
        "Each decision is made at 23:00 IST using only report cells filed by then; it is scored against the same night's "
        "report, filed the next day.",
        "",
        "**A report showing spare beds is not acceptance.** It is the shelter's own end-of-night count, which says only that "
        "beds were unused that night. It does not show that the shelter would have taken this group, at 23:00, on that call. "
        "Every figure below is about reports, never about admissions.",
        "",
        "## Design",
        "",
        f"- **Dev cases**: nights {dn[0]} to {dn[-1]}, seed {SEED}, {len(dev_cases)} cases. Used to compare thresholds.",
        f"- **Test cases**: nights {tn[0]} to {tn[-1]}, seed {TEST_SEED} (new random pickups and groups; the {len(LANDMARKS)} "
        f"landmark pickups are shared with dev), {len(test_cases)} cases. Run once, for the selected threshold only.",
        f"- Each case: one of {len(LANDMARKS) + RANDOM_PICKUPS} pickup points ({len(LANDMARKS)} landmarks + {RANDOM_PICKUPS} seeded "
        f"points 0.5–4 km from a shelter) and one of {len(GROUPS)} fictional groups.",
        "- **Policies**: *Current ranking*: evidence group, then a label that says the shelter suits the group, then travel time. "
        "*Hybrid t km*: for general referrals (adult men only, no wheelchair or de-addiction need), evidence group then "
        "travel time; a shelter whose label suits the group goes first only if it is at most t km further than the nearest "
        "shelter in the best evidence group. Every other group keeps the current ranking. All policies list nearer "
        "shelters with no report showing spare beds last night separately, as unverified alternatives.",
        "- Straight-line distances for every method; no paid routing in the replay.",
        "- Disclosure: the test nights are not untouched data. Before this design was fixed, the first version of this "
        "report covered all six nights, and an exploratory ablation looked at nights 14–16 with the dev seed, including a "
        "pooled (not group-aware) 1 km hybrid. The test cases use a different seed, so their random pickups and groups are "
        "new; the nights' reports are the same.",
        "",
        "### Rules (fixed in code before the test run; committed together with the results)",
        "",
        f"- Selection (dev): {select_threshold.__doc__.split('. ', 1)[1].strip()}",
        f"- Adoption (test): {adopt.__doc__.split('. ', 1)[1].strip()}",
        "",
        "## 1. Threshold comparison on dev cases",
        "",
        *mtable([(m, [r for r in dev if r.method == m]) for m in METHODS], "All dev cases"),
        "",
        "### General referrals (dev)",
        "",
        *mtable([(m, general([r for r in dev if r.method == m])) for m in pol], "General"),
        "",
        "### Groups with specific requirements (dev)",
        "",
        *mtable([(m, specific([r for r in dev if r.method == m])) for m in pol], "Specific"),
        "",
        "### Selection",
        "",
        *[f"- {x}" for x in sel_log],
        "",
    ]
    if chosen is None:
        L += ["No threshold met the selection rule; the current ranking is retained and the test cases were not used.", ""]
    else:
        L += [f"## 2. {chosen} vs current ranking on untouched test cases", "",
              *mtable([(m, [r for r in test if r.method == m]) for m in (CURRENT, chosen)], "All test cases"), "",
              *mtable([(m, general([r for r in test if r.method == m])) for m in (CURRENT, chosen)], "General referrals"), "",
              *mtable([(m, specific([r for r in test if r.method == m])) for m in (CURRENT, chosen)], "Specific requirements"), "",
              "### Adoption check", "", *[f"- {x}" for x in adopt_log], "",
              "First contacts whose report for that night showed them full (test):", "",
              *[f"- {r.method}: case `{r.case.id}`, {r.case.night}, {r.case.place}, {r.case.group_name} → shelter "
                f"{r.pick.codes[0]}" for r in test if r.top_truth == "full"], "",
              f"These are {len({(r.case.night, r.pick.codes[0]) for r in test if r.top_truth == 'full'})} distinct "
              "shelter-night(s). Each pickup-night has three groups, so one shelter-night can count more than once.", "",
              f"**Decision: {'adopt ' + chosen if adopted else 'retain the current ranking'}.**", "",
              "## 3. Test results by group type", "", *by_group(test, [CURRENT, chosen])]
    L += ["## 4. Dev results by group type", "", *by_group(dev, pol)]
    L += ["## Safety checks", "",
          f"- Suitability violations, all policies, dev + test: **{violations([r for r in dev + test if r.method in POLICIES])}**.",
          "- Leakage: `backend/tests/test_replay.py` rewrites every cell filed after each cut-off and asserts that no method's "
          "picks change.",
          "",
          "## Limitations", "",
          f"- Small sample: {len(dn)} dev and {len(tn)} test nights from one week of December. Cases share nights, so they "
          "are not independent; differences of a point or two are within night-to-night noise and no significance is claimed.",
          "- Reports, not admissions (see the top). A shelter whose report showed it full may still have had a bed at 23:00, "
          "and one with spare beds may still have refused.",
          "- Per-group tables are small (tens of cases each); read them as direction, not precision.",
          "- Straight-line distances; synthetic pickups and fictional groups with assumed weights.",
          "- The two fetches of 17 Dec showed no revised cells; 5 late reports appeared with their own filing times.",
          ""]
    return "\n".join(L)


# ---------- labelling ----------

LABEL_N = 40
SHEETS = {"A": list(range(0, 15)) + list(range(30, 40)), "B": list(range(15, 30)) + list(range(30, 40))}


def pick_label_cases(cases: list[Case], rows: list[Row], seed: int = SEED) -> list[Case]:
    rng = random.Random(seed + 1)
    wh = {r.case.id: r for r in rows if r.method == CURRENT and r.top_truth is not None}
    pool = [c for c in cases if c.id in wh]
    chosen: list[Case] = []
    for k, n in (("recommend", 14), ("confirm_first", 13), ("abstain", 13)):
        group = [c for c in pool if wh[c.id].pick.outcome == k]
        chosen += rng.sample(group, min(n, len(group)))
    rest = [c for c in pool if c not in chosen]
    chosen += rng.sample(rest, LABEL_N - len(chosen))
    rng.shuffle(chosen)
    return chosen


def case_card(n: int, case: Case, shelters: list[ShelterFacts]) -> str:
    facts = known_at(shelters, case.cutoff)
    cands = sorted(candidates(facts, case), key=lambda c: (c.dist_m, c.shelter.code))[:8]
    lat, lng = case.pickup
    prev = [case.night - timedelta(days=i) for i in (1, 2, 3)]
    L = [f"## Case {n:02d} (`{case.id}`)", "",
         f"- **When:** {case.night:%a %d %b}, 23:00",
         f"- **Pickup:** {case.place} ({lat:.3f}, {lng:.3f}), [map](https://www.openstreetmap.org/?mlat={lat}&mlon={lng}#map=14/{lat}/{lng})",
         f"- **Group (fictional):** {case.group_name}", "",
         "Nearest shelters not ruled out by their DUSIB label, as known at 23:00 (people / places):", "",
         "| Code | Shelter | Type | km | Label says | " + " | ".join(f"Night of {d:%d %b}" for d in prev) + " |",
         "|---|---|---|---|---|" + "---|" * len(prev)]
    for c in cands:
        su = assess(c.shelter.name, list(case.group))
        label = "suits" if su.verdict is Verdict.YES else "unknown: " + "; ".join(
            ch.subject for ch in su.checks if ch.verdict is Verdict.UNKNOWN)
        cells = []
        for d in prev:
            nc = next((x for x in c.shelter.nights if x.observed_night == d), None)
            cells.append("no report" if nc is None or nc.count is None else f"{nc.count}/{c.shelter.capacity}")
        L.append(f"| {c.shelter.code} | {c.shelter.name} | {c.shelter.shelter_type} | {c.dist_m / 1000:.1f} | {label} | "
                 + " | ".join(cells) + " |")
    return "\n".join(L + [""])


def write_labels(shelters: list[ShelterFacts], cases: list[Case], rows: list[Row], force: bool = False) -> list[Path]:
    chosen = pick_label_cases(cases, rows)
    LABELS.mkdir(exist_ok=True)
    written = []
    for who, idx in SHEETS.items():
        sheet, book = LABELS / f"sheet_{who}.csv", LABELS / f"cases_{who}.md"
        if sheet.exists() and not force:
            raise SystemExit(f"{sheet} exists and may already hold labels. Use --force to overwrite.")
        mine = [chosen[i] for i in idx]
        intro = [f"# Labelling booklet {who} ({len(mine)} cases)", "",
                 "For each case, decide what you would tell a rescue volunteer at 23:00 using **only** the table shown. "
                 f"Then fill the matching row of `sheet_{who}.csv`:", "",
                 "- `decision`: `recommend` (go there: it suits everyone and you expect room), "
                 "`confirm_first` (go there, but call first because its label doesn't say whether it suits someone in the group), "
                 "or `abstain` (nothing here gives enough evidence; call DUSIB's control room).",
                 "- `first_choice` / `second_choice`: the shelter codes you would call first and second (blank if none).",
                 "- `confidence`: 1 (guess) to 3 (sure). `notes`: optional; never any real person's details.", "",
                 "Counts are people / places on that night. \"No report\" means unknown, not empty. "
                 "Judge only what is shown; don't look anything up, and don't compare notes with the other labeller until both sheets are done.", ""]
        book.write_text("\n".join(intro + [case_card(i + 1, c, shelters) for i, c in enumerate(mine)]), encoding="utf-8")
        with sheet.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["n", "case_id", "decision", "first_choice", "second_choice", "confidence", "notes"])
            for i, c in enumerate(mine):
                w.writerow([i + 1, c.id, "", "", "", "", ""])
        written += [book, sheet]
    return written


def score(shelters: list[ShelterFacts], cases: list[Case], rows: list[Row]) -> str:
    by_id = {c.id: c for c in cases}
    by_code = {s.code: s for s in shelters}
    wh = {r.case.id: r for r in rows if r.method == CURRENT}
    sheets = {}
    for who in SHEETS:
        p = LABELS / f"sheet_{who}.csv"
        if p.exists():
            with p.open(encoding="utf-8") as f:
                sheets[who] = {r["case_id"]: r for r in csv.DictReader(f) if r["decision"].strip()}
    L = ["# Labelling results", ""]
    if not any(sheets.values()):
        return "\n".join(L + ["No labels yet."])
    if all(sheets.get(w) for w in SHEETS):
        both = sorted(set(sheets["A"]) & set(sheets["B"]))
        same_dec = sum(sheets["A"][i]["decision"].strip() == sheets["B"][i]["decision"].strip() for i in both)
        same_first = sum(sheets["A"][i]["first_choice"].strip() == sheets["B"][i]["first_choice"].strip() for i in both)
        L += [f"Overlap ({len(both)} cases labelled by both): same decision {same_dec}/{len(both)}, "
              f"same first choice {same_first}/{len(both)}.", ""]
    agree = total = 0
    human = Counter()
    for labels in sheets.values():
        for cid, lab in labels.items():
            total += 1
            agree += lab["decision"].strip() == wh[cid].pick.outcome
            code = lab["first_choice"].strip()
            if code in by_code:
                human[truth(by_code[code], by_id[cid].night, len(by_id[cid].group))] += 1
    hn = sum(human.values())
    L += [f"App decision matches the human decision in {agree}/{total} labels.",
          f"Human first choices, judged by that night's report (not acceptance): spare beds {pct(human['room'], hn)}, "
          f"full {pct(human['full'], hn)}, did not report {pct(human['silent'], hn)} (n={hn})."]
    return "\n".join(L)


def label_set(shelters: list[ShelterFacts]) -> tuple[list[Case], list[Row]]:
    """The labelling sheets were drawn from this exact case list (seed 2026, all target nights) using the
    current ranking's outcomes; keep it stable so sheet case IDs keep pointing at the same cases."""
    cases = make_cases(shelters)
    return cases, replay(shelters, cases, {CURRENT: POLICIES[CURRENT]})


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["run", "labels", "score"])
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    shelters, ids = load()
    if a.cmd == "run":
        dev_n, test_n = split_nights(shelters)
        dev_cases, test_cases = make_cases(shelters, SEED, dev_n), make_cases(shelters, TEST_SEED, test_n)
        dev = replay(shelters, dev_cases)
        chosen, sel_log = select_threshold(dev)
        test, adopted, adopt_log = [], None, []
        if chosen is not None:  # the test cases are touched once, for the selected threshold only
            test = replay(shelters, test_cases, {CURRENT: POLICIES[CURRENT], chosen: POLICIES[chosen]})
            adopted, adopt_log = adopt(test, chosen)
        RESULTS.write_text(report(dev, test, dev_cases, test_cases, ids, chosen, sel_log, adopted, adopt_log), encoding="utf-8")
        print(*sel_log, *adopt_log, f"adopted={adopted}", f"wrote {RESULTS}", sep="\n")
        return
    cases, rows = label_set(shelters)
    if a.cmd == "labels":
        for p in write_labels(shelters, cases, rows, a.force):
            print("wrote", p)
    else:
        print(score(shelters, cases, rows))


if __name__ == "__main__":
    sys.exit(main())
