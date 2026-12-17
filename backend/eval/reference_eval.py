"""Differential evaluation: production against the independent reference (eval/reference.py).

Run from backend/:  uv run python eval/reference_eval.py
Writes docs/REFERENCE_EVAL.md. Uses only replay.py's data loading and case generation (snapshots,
leakage guard, pickups, groups); every verdict, distance and outcome on the reference side comes
from reference.py.
"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict
from pathlib import Path

import replay as rp
from golden import golden, parse_group
from reference import (
    NO, UNKNOWN, YES, REACH_M, RefNight, RefPerson, classify, ref_distance_m, ref_group,
    ref_latest_night, ref_outcome, ref_room_last_night,
)

from warmhandoff.domain.ranking import MAX_STRAIGHT_M, Outcome, decide
from warmhandoff.domain.suitability import Category, Person, assess

OUT = Path(__file__).resolve().parents[2] / "docs" / "REFERENCE_EVAL.md"
GROUPS = {name: tuple(RefPerson(p.category.value, p.wheelchair, p.deaddiction) for p in grp)
          for name, grp, _ in rp.GROUPS}


def prod_verdict(name: str, grp: tuple[RefPerson, ...]) -> str:
    return assess(name, [Person(Category(p.category), wheelchair=p.wheelchair, deaddiction=p.deaddiction)
                         for p in grp]).verdict.value


def golden_section() -> tuple[list[str], Counter]:
    rows = golden()
    ref_ok = sum(ref_group(r.name, parse_group(r.group)) <= r.acceptable for r in rows)
    cls = Counter()
    bad = []
    for r in rows:
        pv = prod_verdict(r.name, parse_group(r.group))
        c = classify(pv, r.acceptable)
        cls[c or "agrees"] += 1
        if c:
            bad.append(f"| {r.name} | {r.group} | {'/'.join(sorted(r.acceptable))} | {pv} | {c} | {r.why} |")
    adv = sum("adversarial" in r.why for r in rows)
    L = [f"{len(rows)} hand-written cases ({len(rows) - adv} real DUSIB names, {adv} adversarial names).", "",
         f"- Reference inside the golden answer: **{ref_ok}/{len(rows)}**.",
         f"- Production: agrees {cls['agrees']}, conservative {cls['conservative']}, unsafe {cls['unsafe']}, "
         f"excludes {cls['excludes']}, other {cls['other']}.", ""]
    if bad:
        L += ["| Shelter name | Group | Golden | Production | Class | Why |", "|---|---|---|---|---|---|", *bad, ""]
    return L, cls


def census_section(shelters) -> tuple[list[str], Counter]:
    """Every real shelter name × every replay group type."""
    cls = Counter()
    examples = defaultdict(list)
    by_group = defaultdict(Counter)
    for s in shelters:
        for gname, grp in GROUPS.items():
            c = classify(prod_verdict(s.name, grp), ref_group(s.name, grp)) or "agrees"
            cls[c] += 1
            by_group[gname][c] += 1
            if c != "agrees" and len(examples[(c, gname)]) < 2:
                examples[(c, gname)].append(s.name)
    n = sum(cls.values())
    L = [f"{len(shelters)} shelters × {len(GROUPS)} group types = {n} verdicts.", "",
         "| Group | Agrees | Conservative | Unsafe | Excludes | Other |", "|---|---|---|---|---|---|"]
    for g, c in by_group.items():
        L.append(f"| {g} | {c['agrees']} | {c['conservative']} | {c['unsafe']} | {c['excludes']} | {c['other']} |")
    L += [f"| **All** | {cls['agrees']} | {cls['conservative']} | {cls['unsafe']} | {cls['excludes']} | {cls['other']} |", ""]
    if examples:
        L += ["Examples:", ""] + [f"- {c}, {g}: {'; '.join(names)}" for (c, g), names in sorted(examples.items())] + [""]
    return L, cls


def case_section(shelters) -> tuple[list[str], dict]:
    dev_n, test_n = rp.split_nights(shelters)
    cases = rp.make_cases(shelters, rp.SEED, dev_n) + rp.make_cases(shelters, rp.TEST_SEED, test_n)
    inv = Counter()
    agree = {"spec": Counter(), "broad": Counter()}
    agree_by_group = defaultdict(lambda: {"spec": Counter(), "broad": Counter()})
    mism = []
    for case in cases:
        facts = rp.known_at(shelters, case.cutoff)
        d = decide(facts, list(case.group), case.pickup, case.cutoff)
        grp = GROUPS[case.group_name]
        size = len(grp)
        nights = {s.code: [RefNight(n.observed_night, n.count, n.reported_at) for n in s.nights] for s in facts}
        latest = ref_latest_night(list(nights.values()), case.cutoff)
        room = {s.code: ref_room_last_night(nights[s.code], s.capacity, latest, case.cutoff, size) for s in facts}
        reach = [s for s in facts if s.lat is not None and s.lng is not None
                 and ref_distance_m(case.pickup, (s.lat, s.lng)) <= REACH_M]

        # invariants on production's own decision
        inv["cases"] += 1
        inv["more than 5 options"] += len(d.options) > 5
        inv["option ruled out by its label"] += any(o.suitability.verdict.value == NO for o in d.options)
        inv["option beyond 12 km"] += any(o.straight_m > MAX_STRAIGHT_M + 1 for o in d.options)
        inv["recommend/confirm without room last night first"] += (
            d.outcome is not Outcome.ABSTAIN and not room[d.options[0].shelter.code])
        inv["recommend with unknown suitability first"] += (
            d.outcome is Outcome.RECOMMEND and d.options[0].suitability.verdict.value != YES)
        inv["unverified listed as an option too"] += bool({a.shelter.code for a in d.unverified_nearby}
                                                          & {o.shelter.code for o in d.options})
        inv["unverified that reported room"] += any(room[a.shelter.code] for a in d.unverified_nearby)

        for reading, men in (("spec", YES), ("broad", UNKNOWN)):
            acc = ref_outcome([(ref_group(s.name, grp, men), room[s.code]) for s in reach])
            ok = d.outcome.value in acc
            agree[reading][ok] += 1
            agree_by_group[case.group_name][reading][ok] += 1
            if not ok and reading == "broad" and len(mism) < 10:
                mism.append(f"- `{case.id}` {case.night} {case.place}, {case.group_name}: production "
                            f"{d.outcome.value}, reference {'/'.join(sorted(acc))}")
    n = len(cases)
    pct = lambda c: f"{100 * c[True] / max(1, c[True] + c[False]):.1f}% ({c[True]}/{c[True] + c[False]})"  # noqa: E731
    L = [f"{n} replay cases (dev nights {dev_n[0]}–{dev_n[-1]}, test nights {test_n[0]}–{test_n[-1]}), each "
         "decided by production at 23:00 IST with only the reports filed by then.", "",
         "### Invariants on every production decision", "", "| Check | Violations |", "|---|---|",
         *[f"| {k} | {v} |" for k, v in inv.items() if k != "cases"], "",
         "### Outcome agreement with the reference", "",
         "The reference works out the outcome from its own verdicts, its own room check and its own distance. "
         "Two readings of the rule for men at unlabelled shelters are shown (see finding F1).", "",
         "| Group | Spec reading (man = yes) | D-15 broad reading (man = unknown) |", "|---|---|---|",
         *[f"| {g} | {pct(v['spec'])} | {pct(v['broad'])} |" for g, v in agree_by_group.items()],
         f"| **All** | {pct(agree['spec'])} | {pct(agree['broad'])} |", ""]
    off = [g for g, v in agree_by_group.items() if v["broad"][False]]
    L += [f"Under the broad reading, every disagreement is in: {', '.join(off) or 'none'}; every other group agrees "
          "on every case. See findings F4 and F5.", ""]
    if mism:
        L += ["Disagreements under the broad reading (first 10):", "", *mism, ""]
    return L, {"inv": inv, "agree": agree}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    shelters, ids = rp.load()
    g_lines, g_cls = golden_section()
    c_lines, c_cls = census_section(shelters)
    k_lines, k = case_section(shelters)
    L = [
        "# Reference evaluation: production against an independent implementation",
        "",
        f"Generated by `backend/eval/reference_eval.py` from snapshots {', '.join(f'`{i}`' for i in ids)}.",
        "This replaces manual labelling by teammates. It does not change the replay results (`docs/RESULTS.md`) "
        "or the ranking decision (D-40).",
        "",
        "## Method",
        "",
        "- **Reference** (`backend/eval/reference.py`): suitability, room and outcome rules written from the design "
        "spec (§5.2–5.3) and decisions D-15 and D-25. It has its own label parser and its own distance function, and "
        "it never imports production's suitability code, so production is not judged by itself. Where the spec "
        "leaves a case open the reference accepts a set of verdicts rather than guessing one.",
        "- **Golden table** (`backend/eval/golden_suitability.csv`): expected verdicts written by hand from each "
        "shelter name and the spec, without running either implementation. It includes adversarial names "
        "(place names that contain gender words, Hindi labels, upper case, two labels, dates in brackets).",
        "- **Boundary tests** (`backend/tests/test_boundaries.py`): hand-written expectations at the edges: exactly "
        "full, group size, over capacity, a report filed at the cut-off and one second later, null counts, zero or "
        "missing capacity, the 12 km limit, missing coordinates, ties, the 5-option cap, stale vs fresh reports.",
        "- **Classes of disagreement**: *unsafe* (production says suits, reference does not allow it); *excludes* "
        "(production rules out a shelter the reference allows); *conservative* (production asks to confirm what the "
        "spec settles); *other*.",
        "- **Reports are not admissions.** \"Room\" means the shelter's own end-of-night count left beds unused.",
        "",
        "## 1. Golden table",
        "",
        *g_lines,
        "## 2. Every real shelter × every group type",
        "",
        *c_lines,
        "## 3. Replay cases",
        "",
        *k_lines,
        "## Findings",
        "",
        "- **F1. Men at unlabelled shelters (spec vs production).** Spec §5.2 says a man is eligible unless the "
        "shelter is labelled women-only or family-only. Production treats an unlabelled shelter as *unknown* for "
        "men too (a broad reading of D-15). That is conservative, not unsafe: the volunteer is asked to confirm on "
        "the call. It is also why the current ranking prefers far-away \"(Men)\"-labelled shelters (see "
        "`docs/RESULTS.md`). Not changed here: it would change the ranking, which D-40 keeps.",
        "- **F4. De-addiction support (open, overclaims).** Spec §5.2 keeps shelters not labelled for "
        "de-addiction *eligible-unknown* for someone who wants that support. Production treats the need as a "
        "preference and says \"suits\" at \"(Men)\" shelters, so it recommends outright where the spec asks for "
        "\"confirm first\". This is the census's 5 *unsafe* verdicts and most outcome disagreements for that group. "
        "Not changed here: it changes replay outcomes, which this evaluation was asked to preserve.",
        "- **F5. A lone woman at a family shelter (open, conservative).** The spec says a woman is eligible at a "
        "family shelter; production says *unknown* unless she has a child with her. This explains the \"1 woman\" "
        "outcome disagreements.",
        "- **F2. Fixed: gender words inside place names.** Before this evaluation, \"Ladies Park Road (Men)\" and "
        "\"Women's College Road\" were read as women's shelters (unsafe), and \"(Men) (Family)\" ruled out a woman "
        "with a child. Production now reads gender and family words only where a label sits. No real DUSIB "
        "shelter's verdict changed for any group type (checked on all 382), so the replay results are unchanged.",
        "- **F3. Fixed: missing capacity.** A shelter with no capacity crashed the evidence step; it is now "
        "\"room unknown\". The current data has none (one shelter, 831, has capacity 0, which already meant no room).",
        "",
        "## Limitations",
        "",
        "- **Not independent people.** The same builder wrote production, the reference and the golden table. "
        "Separate code and hand-written expectations catch slips and parser bugs, not a misreading of the spec "
        "shared by all three. A teammate or a shelter worker reviewing the golden table would be stronger evidence.",
        "- **The spec is the reference.** If the spec is wrong about who a shelter takes, both sides can agree and "
        "still be wrong. DUSIB labels are the only source; real admission rules are not published.",
        "- **Golden table size.** "
        f"{len(golden())} rows. Real names cover every label pattern in today's data; adversarial names are invented.",
        "- **Outcome agreement is about rules, not about whether people got a bed.** Room comes from end-of-night "
        "counts; acceptance is never observed.",
        "- **Distances.** Both sides use straight-line distance on a sphere; a shelter within a few metres of "
        "12 km could fall either side. No road routing in this evaluation.",
        "",
    ]
    OUT.write_text("\n".join(L), encoding="utf-8")
    print(f"golden: {dict(g_cls)}\ncensus: {dict(c_cls)}\ninvariants: {dict(k['inv'])}\n"
          f"agree spec {dict(k['agree']['spec'])} broad {dict(k['agree']['broad'])}\nwrote {OUT}")


if __name__ == "__main__":
    main()
