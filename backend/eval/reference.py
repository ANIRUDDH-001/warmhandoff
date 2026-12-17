"""Independent reference evaluator for suitability and outcomes.

Written from the design spec (docs/superpowers/specs/2026-12-17-warmhandoff-design.md §5.2, §5.3)
and decisions D-15 and D-25, **without importing production suitability code**: this module does
not import ``warmhandoff.domain.suitability`` and has its own label parser.

Where the spec leaves a case open, the reference returns a *set* of acceptable verdicts instead of
guessing one. Each disagreement with production is classed by what it would mean for a volunteer:

* ``unsafe``: production says ``yes`` where the reference accepts only ``unknown``/``no``,
  so a shelter would be called suitable without evidence.
* ``excludes``: production says ``no`` where the reference accepts only ``yes``/``unknown``,
  so a usable shelter would be hidden.
* ``conservative``: production says ``unknown`` where the reference says ``yes``,
  so the volunteer is asked to confirm something the label already settles.
* ``other``: any remaining mismatch.

Limitations (repeated in docs/REFERENCE_EVAL.md): the same builder wrote this and production, so
shared misreadings of the spec are not caught; the spec itself is the reference, so a wrong spec
is not caught either.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from itertools import product

YES, UNKNOWN, NO = "yes", "unknown", "no"
ORDER = {NO: 0, UNKNOWN: 1, YES: 2}


def _worst(*vs: str) -> str:
    return min(vs, key=ORDER.__getitem__)


# ---------- labels: an independent parser ----------
#
# A label describes *who the shelter is for*: text inside brackets, "for X" at the end, "X Shelter",
# or a short trailing tag after a dash/comma or as the last word. A word inside a place name
# ("Lady Hardinge Hospital", "Girl School", "Kamaleshwar") is not a label.

_BRACKETS = re.compile(r"\(([^()]*)\)")


def _segments(name: str) -> list[str]:
    segs = [m.group(1) for m in _BRACKETS.finditer(name)]
    outside = re.sub(r"\s+", " ", _BRACKETS.sub(" ", name)).strip()
    segs += re.findall(r"\bfor\s+([a-z ]+)$", outside, flags=re.I)
    segs += re.findall(r"\b([a-z]+)\s+shelter\b", outside, flags=re.I)
    tail = re.split(r"[,\-]", outside)[-1].strip()
    if len(tail.split()) <= 2:
        segs.append(tail)
    segs += re.findall(r"([a-z]+)\s*$", outside, flags=re.I)
    return [s.lower() for s in segs]


def _has(segs: list[str], words: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b(?:{'|'.join(words)})\b", s) for s in segs)


@dataclass(frozen=True)
class RefLabels:
    women: bool
    men: bool
    family: bool
    deaddiction: bool
    recovery: bool
    handicapped: bool


def ref_labels(name: str) -> RefLabels:
    segs = _segments(name)
    whole = name.lower()
    return RefLabels(
        women=_has(segs, ("women", "woman", "ladies", "female", "mahila")),
        men=_has(segs, ("men", "male", "males", "purush")),
        family=_has(segs, ("family", "families")),
        deaddiction=bool(re.search(r"\bde-?\s?addiction\b|\bdrug addicts?\b|\bdrug rehabilitation\b", whole)),
        recovery=bool(re.search(r"\brecovery shelter\b", whole)),
        handicapped=bool(re.search(r"\bhandicapped\b|\bdivyang\b|\bdisabled\b", whole)),
    )


# ---------- per-person acceptable verdicts (spec §5.2, D-15) ----------

@dataclass(frozen=True)
class RefPerson:
    category: str  # woman, man, transgender, girl, boy, child, not_disclosed
    wheelchair: bool = False
    deaddiction: bool = False


def _gender(p: RefPerson, lab: RefLabels, group: tuple[RefPerson, ...], men_default: str = YES) -> frozenset[str]:
    if lab.recovery:  # for people recovering from illness, not a general bed
        return frozenset({NO, UNKNOWN})
    family_group = any(q.category in ("girl", "boy", "child") for q in group) or (
        any(q.category == "woman" for q in group) and any(q.category == "man" for q in group))
    c = p.category
    if c == "woman":
        if lab.women or lab.family:
            return frozenset({YES})
        if lab.men:
            return frozenset({NO})
        return frozenset({UNKNOWN})  # D-15: no label never means eligible
    if c == "man":
        if lab.women and not lab.family and not lab.men:
            return frozenset({NO})
        if lab.family and not lab.men:
            return frozenset({YES}) if family_group else frozenset({NO, UNKNOWN})
        if lab.men:
            return frozenset({YES})
        # Spec §5.2: a man is eligible unless the shelter is labelled women-only or family-only.
        # D-15 names women, families and children only, so an unlabelled shelter is "yes" for a man.
        # ``men_default=UNKNOWN`` gives the broader reading of D-15 that production follows.
        return frozenset({men_default})
    if c in ("girl", "boy", "child"):
        if lab.family:
            return frozenset({YES})
        if lab.women and c in ("girl", "child"):
            return frozenset({UNKNOWN})  # women-only: children allowed is not stated
        if lab.men and c in ("girl", "child"):
            return frozenset({NO})
        return frozenset({UNKNOWN, NO})
    # transgender, not_disclosed: no DUSIB label speaks to them, so never "yes"
    if lab.women or lab.men:
        return frozenset({UNKNOWN, NO})
    return frozenset({UNKNOWN})


def _needs(p: RefPerson, lab: RefLabels, name: str = "") -> frozenset[str]:
    out = {YES}
    if p.wheelchair:
        # D-44: neither a floor nor a disability label states step-free access, so it is never "yes".
        out = {UNKNOWN}
    if p.deaddiction:
        # D-43 (spec 5.2): support counts only when the label offers it for the whole building. A building whose
        # floors serve different groups ("(GF)-..., (FF & SF)-Children Drug Rehabilitation") does not settle it.
        mixed = bool(re.search(r"\(\s*g\.?\s*f\.?\s*\)\s*-", name, flags=re.I))
        out = {_worst(a, b) for a in out for b in ({YES} if lab.deaddiction and not mixed else {UNKNOWN})}
    elif lab.deaddiction and not lab.handicapped:
        out = {_worst(a, b) for a in out for b in (NO, UNKNOWN)}  # a de-addiction unit, not a general bed
    return frozenset(out)


def ref_group(name: str, group: tuple[RefPerson, ...], men_default: str = YES) -> frozenset[str]:
    """Acceptable verdicts for the whole group. The group stays together, so the worst person decides."""
    lab = ref_labels(name)
    per = [frozenset(_worst(a, b) for a in _gender(p, lab, group, men_default) for b in _needs(p, lab, name)) for p in group]
    return frozenset(_worst(*combo) for combo in product(*per))


def classify(prod: str, acceptable: frozenset[str]) -> str | None:
    if prod in acceptable:
        return None
    if prod == YES:
        return "unsafe"
    if prod == NO:
        return "excludes"
    if prod == UNKNOWN and acceptable == {YES}:
        return "conservative"
    return "other"


# ---------- evidence and outcome (spec §5.3, D-25) ----------

@dataclass(frozen=True)
class RefNight:
    night: date
    count: int | None
    filed: datetime | None


def _visible(n: RefNight, cutoff: datetime) -> bool:
    return n.count is not None and n.filed is not None and n.filed <= cutoff


def ref_latest_night(all_nights: list[list[RefNight]], cutoff: datetime) -> date | None:
    seen = [n.night for ns in all_nights for n in ns if _visible(n, cutoff)]
    return max(seen) if seen else None


def ref_room_last_night(nights: list[RefNight], capacity: int | None, latest: date | None,
                        cutoff: datetime, size: int) -> bool:
    """A count filed by the cut-off, for the latest reported night, that leaves a bed for every person."""
    if latest is None or not capacity or capacity <= 0:
        return False
    return any(n.night == latest and _visible(n, cutoff) and capacity - n.count >= size for n in nights)


def ref_outcome(candidates: list[tuple[frozenset[str], bool]]) -> frozenset[str]:
    """Acceptable outcomes from (acceptable verdicts, room last night) for every shelter within reach.

    D-25: recommend when a shelter that suits everyone reported room last night; confirm first when only
    shelters of unknown suitability did; abstain when none did. Ambiguous verdicts widen the set.
    """
    sure = [acc for acc, room in candidates if room and NO not in acc]
    maybe = [acc for acc, room in candidates if room and NO in acc and acc != {NO}]
    out: set[str] = set()
    if any(acc == {YES} for acc in sure):
        return frozenset({"recommend"})
    if any(YES in acc for acc in sure + maybe):
        out.add("recommend")
    if sure or maybe:
        out.add("confirm_first")
    if not sure:
        out.add("abstain")
    return frozenset(out)


def ref_distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance (spherical Earth, mean radius)."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6_371_008.8 * math.asin(math.sqrt(h))


REACH_M = 12_000  # spec: shelters within 12 km straight line are in reach
