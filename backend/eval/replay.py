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
    IST, MAX_STRAIGHT_M, NightCount, Outcome, ShelterFacts, decide, evidence, haversine_m,
    latest_reported_night,
)
from warmhandoff.domain.suitability import Category, Person, Verdict, assess

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
LABELS = HERE / "labelling"
RESULTS = HERE.parent.parent / "docs" / "RESULTS.md"
SEED = 2026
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


def make_cases(shelters: list[ShelterFacts], seed: int = SEED) -> list[Case]:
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
    for night in target_nights(shelters):
        for place, pt in pickups:
            for g in rng.choices(names, weights, k=GROUPS_PER_PICKUP_NIGHT):
                cases.append(Case(f"C{len(cases) + 1:04d}", night, pt, place, g, by_name[g]))
    return cases


# ---------- methods ----------

@dataclass(frozen=True)
class Cand:
    shelter: ShelterFacts
    verdict: Verdict
    dist_m: float
    had_room: bool | None
    last_night: date | None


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
        out.append(Cand(s, su.verdict, d, ev.had_room, ev.last_night))
    return out


@dataclass(frozen=True)
class Pick:
    codes: tuple[str, ...]  # contact order, at most TOP
    outcome: str  # "recommend", "confirm_first", "abstain"; baselines always "send"
    top_verdict: Verdict | None


def _baseline(cands: list[Cand], key) -> Pick:
    order = sorted(cands, key=key)[:TOP]
    return Pick(tuple(c.shelter.code for c in order), "send", order[0].verdict if order else None)


def nearest(cands, case, facts):
    return _baseline(cands, lambda c: (c.dist_m, c.shelter.code))


def nearest_with_room(cands, case, facts):
    """Nearest shelter whose last report, of any age, showed room for the group."""
    return _baseline(cands, lambda c: (c.had_room is not True, c.dist_m, c.shelter.code))


def freshest_with_room(cands, case, facts):
    """Shelters with room on their last report, most recent report first, then nearest."""
    return _baseline(cands, lambda c: (c.had_room is not True, -(c.last_night.toordinal() if c.last_night else 0),
                                       c.dist_m, c.shelter.code))


def warmhandoff(cands, case, facts):
    d = decide(facts, list(case.group), case.pickup, case.cutoff)
    top = d.options[0].suitability.verdict if d.options else None
    return Pick(tuple(o.shelter.code for o in d.options), d.outcome.value, top)


def warmhandoff_margin(cands, case, facts):
    """Pre-registered candidate change (fixed before any result was seen): among shelters that reported
    room last night, put those with a margin of at least 2 beds beyond the group first, on the idea that
    a shelter with 1 spare bed at the end of last night is likely to fill by 23:00."""
    d = decide(facts, list(case.group), case.pickup, case.cutoff)
    size = len(case.group)

    def tight(o):
        e = o.evidence
        return o.evidence_group == 0 and e.last_count is not None and o.shelter.capacity - e.last_count < size + 2

    opts = sorted(d.options, key=lambda o: (o.evidence_group, tight(o), o.suitability.verdict is not Verdict.YES,
                                            o.leg.seconds, o.shelter.code))
    if not opts or opts[0].evidence_group != 0:
        outcome = Outcome.ABSTAIN
    elif opts[0].suitability.verdict is Verdict.YES:
        outcome = Outcome.RECOMMEND
    else:
        outcome = Outcome.CONFIRM_FIRST
    return Pick(tuple(o.shelter.code for o in opts), outcome.value, opts[0].suitability.verdict if opts else None)


METHODS = {
    "Nearest suitable": nearest,
    "Nearest with room (any age)": nearest_with_room,
    "Freshest with room": freshest_with_room,
    "WarmHandoff (current)": warmhandoff,
    "WarmHandoff + margin (candidate)": warmhandoff_margin,
}


# ---------- replay ----------

@dataclass(frozen=True)
class Row:
    case: Case
    method: str
    pick: Pick
    top_truth: str | None  # None when there was no candidate at all
    top_km: float | None
    nearest_truth: str | None
    added_km: float | None
    first_room: int | None  # 1-based position of the first truly-roomy shelter in the contact order
    cand_truth: Counter
    any_room: bool


def replay(shelters: list[ShelterFacts], cases: list[Case]) -> list[Row]:
    rows = []
    by_code = {s.code: s for s in shelters}
    for case in cases:
        facts = known_at(shelters, case.cutoff)
        cands = candidates(facts, case)
        size = len(case.group)
        dist = {c.shelter.code: c.dist_m for c in cands}
        cand_truth = Counter(truth(by_code[c.shelter.code], case.night, size) for c in cands)
        near = min(cands, key=lambda c: (c.dist_m, c.shelter.code), default=None)
        near_truth = truth(by_code[near.shelter.code], case.night, size) if near else None
        for name, fn in METHODS.items():
            pick = fn(cands, case, facts)
            truths = [truth(by_code[c], case.night, size) for c in pick.codes]
            top_km = dist[pick.codes[0]] / 1000 if pick.codes else None
            rows.append(Row(case, name, pick, truths[0] if truths else None, top_km, near_truth,
                            None if top_km is None else top_km - near.dist_m / 1000,
                            next((i + 1 for i, t in enumerate(truths) if t == "room"), None),
                            cand_truth, cand_truth["room"] > 0))
    return rows


# ---------- report ----------

def pct(n: int, d: int) -> str:
    return "–" if d == 0 else f"{100 * n / d:.1f}%"


def med(xs) -> str:
    xs = [x for x in xs if x is not None]
    return "–" if not xs else f"{statistics.median(xs):.2f}"


def p90(xs) -> str:
    xs = sorted(x for x in xs if x is not None)
    return "–" if not xs else f"{xs[min(len(xs) - 1, int(0.9 * len(xs)))]:.2f}"


def table(rows: list[Row], label: str) -> list[str]:
    out = [f"| Method ({label}) | First contact had room | …was full | …did not report | Room within first {TOP} contacts | Median km | Median added km vs nearest | P90 added km |",
           "|---|---|---|---|---|---|---|---|"]
    for name in METHODS:
        rs = [r for r in rows if r.method == name and r.top_truth is not None]
        n = len(rs)
        c = Counter(r.top_truth for r in rs)
        out.append(f"| {name} | {pct(c['room'], n)} | {pct(c['full'], n)} | {pct(c['silent'], n)} | "
                   f"{pct(sum(r.first_room is not None for r in rs), n)} | {med(r.top_km for r in rs)} | "
                   f"{med(r.added_km for r in rs)} | {p90(r.added_km for r in rs)} |")
    return out


def report(rows: list[Row], cases: list[Case], snapshot_ids: list[str]) -> str:
    nights = sorted({c.night for c in cases})
    wh = [r for r in rows if r.method == "WarmHandoff (current)"]
    with_cands = [r for r in wh if r.top_truth is not None]
    base = Counter()
    for r in with_cands:
        base.update(r.cand_truth)
    nb = sum(base.values())
    L = [
        "# Results: historical replay",
        "",
        f"Generated by `backend/eval/replay.py run` (seed {SEED}) from snapshots {', '.join(f'`{i}`' for i in snapshot_ids)}.",
        f"Decision time 23:00 IST on each target night ({nights[0]} to {nights[-1]}, {len(nights)} nights);",
        "only report cells filed at or before that time are visible. Truth is the same night's count, filed the next day.",
        "",
        f"**{len(cases)} cases** = {len(nights)} nights × {len(LANDMARKS) + RANDOM_PICKUPS} pickup points "
        f"({len(LANDMARKS)} landmarks + {RANDOM_PICKUPS} seeded points 0.5–4 km from a shelter) × {GROUPS_PER_PICKUP_NIGHT} fictional groups each.",
        f"{len(with_cands)} cases had at least one suitable, located shelter within 12 km.",
        "",
        "## How to read this",
        "",
        "- **Room / full / did not report** describe the first shelter each method would contact, judged by that night's own report. "
        "\"Did not report\" is never counted as room or as full.",
        f"- **Room within first {TOP} contacts**: one of the first {TOP} shelters in the method's order truly had room.",
        "- **Added km**: straight-line distance of the first contact minus that of the nearest suitable shelter.",
        "- Every method uses the same facts, the same suitability filter and the same 12 km candidate set; only the order differs.",
        "- WarmHandoff abstains when nothing reported room last night (see below); its first contact is still scored so the rows compare like with like.",
        "",
        f"**Base rate**: across all candidate shelters in these cases, {pct(base['room'], nb)} truly had room, "
        f"{pct(base['full'], nb)} were full and {pct(base['silent'], nb)} did not report. "
        "A method that picked at random would land near these numbers.",
        "",
        "## All cases",
        "",
        *table(rows, "all cases"),
        "",
        "## Hard cases: the nearest suitable shelter was full or did not report that night",
        "",
    ]
    hard_ids = {r.case.id for r in wh if r.nearest_truth in ("full", "silent")}
    L += [f"{len(hard_ids)} of {len(with_cands)} cases ({pct(len(hard_ids), len(with_cands))}).", ""]
    L += table([r for r in rows if r.case.id in hard_ids], "hard cases")
    L += ["", "## By group size", ""]
    for label, test in (("1 person", lambda c: len(c.group) == 1), ("2 or more", lambda c: len(c.group) > 1)):
        L += [f"### {label}", "", *table([r for r in rows if test(r.case)], label), ""]
    L += ["## WarmHandoff outcomes", "",
          "| Method | Recommend | Confirm suitability first | Abstain | Abstained, yet some candidate truly had room |",
          "|---|---|---|---|---|"]
    for name in ("WarmHandoff (current)", "WarmHandoff + margin (candidate)"):
        rs = [r for r in rows if r.method == name and r.top_truth is not None]
        c = Counter(r.pick.outcome for r in rs)
        ab = [r for r in rs if r.pick.outcome == "abstain"]
        L.append(f"| {name} | {pct(c['recommend'], len(rs))} | {pct(c['confirm_first'], len(rs))} | {pct(c['abstain'], len(rs))} | "
                 f"{pct(sum(r.any_room for r in ab), len(ab))} of abstentions |")
    sent = [r for r in wh if r.pick.outcome in ("recommend", "confirm_first")]
    sc = Counter(r.top_truth for r in sent)
    L += ["", f"When WarmHandoff did not abstain ({len(sent)} cases), its first shelter truly had room in {pct(sc['room'], len(sent))}, "
          f"was full in {pct(sc['full'], len(sent))} and did not report in {pct(sc['silent'], len(sent))}.", ""]
    L += ["## Per night (WarmHandoff current vs nearest suitable)", "",
          "| Night | Cases | WarmHandoff: room / full / silent | Nearest: room / full / silent |", "|---|---|---|---|"]
    for night in nights:
        parts = []
        for name in ("WarmHandoff (current)", "Nearest suitable"):
            rs = [r for r in rows if r.method == name and r.case.night == night and r.top_truth is not None]
            c = Counter(r.top_truth for r in rs)
            parts.append(f"{pct(c['room'], len(rs))} / {pct(c['full'], len(rs))} / {pct(c['silent'], len(rs))}")
        n = len([r for r in wh if r.case.night == night and r.top_truth is not None])
        L.append(f"| {night} | {n} | {parts[0]} | {parts[1]} |")
    viol = [r for r in rows if r.pick.top_verdict is Verdict.NO
            or (r.method.startswith("WarmHandoff") and r.pick.top_verdict is Verdict.UNKNOWN and r.pick.outcome == "recommend")]
    L += ["", "## Safety checks", "",
          f"- Suitability violations (first contact unsuitable, or an unknown-suitability shelter recommended without \"confirm first\"): **{len(viol)}**.",
          "- Leakage: `backend/tests/test_replay.py` blanks every cell filed after each cut-off and asserts the decision is unchanged.",
          "",
          "## Limitations", "",
          f"- Small sample: {len(nights)} nights from one week of December. Cases share nights, so they are not independent; no significance is claimed.",
          "- Truth is the end-of-night count. Spare beds at the end of the night mean there was room; a shelter that ended full may still have had room at 23:00. Hits are sound, misses are overstated.",
          "- Straight-line distances for every method (no paid routing in a bulk replay).",
          "- Synthetic pickups and fictional groups; the group weights are an assumption, not measured demand.",
          "- The two fetches of 17 Dec showed no revised cells; 5 late reports appeared, each with its own filing time, so the time cut-off handles them.",
          ""]
    return "\n".join(L)


# ---------- labelling ----------

LABEL_N = 40
SHEETS = {"A": list(range(0, 15)) + list(range(30, 40)), "B": list(range(15, 30)) + list(range(30, 40))}


def pick_label_cases(cases: list[Case], rows: list[Row], seed: int = SEED) -> list[Case]:
    rng = random.Random(seed + 1)
    wh = {r.case.id: r for r in rows if r.method == "WarmHandoff (current)" and r.top_truth is not None}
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
    wh = {r.case.id: r for r in rows if r.method == "WarmHandoff (current)"}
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
          f"Human first choices, judged by that night's report: room {pct(human['room'], hn)}, "
          f"full {pct(human['full'], hn)}, did not report {pct(human['silent'], hn)} (n={hn})."]
    return "\n".join(L)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["run", "labels", "score"])
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    shelters, ids = load()
    cases = make_cases(shelters)
    rows = replay(shelters, cases)
    if a.cmd == "run":
        RESULTS.write_text(report(rows, cases, ids), encoding="utf-8")
        print(f"wrote {RESULTS} ({len(cases)} cases)")
    elif a.cmd == "labels":
        for p in write_labels(shelters, cases, rows, a.force):
            print("wrote", p)
    else:
        print(score(shelters, cases, rows))


if __name__ == "__main__":
    sys.exit(main())
