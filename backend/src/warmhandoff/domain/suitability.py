"""Hard suitability constraints from explicit DUSIB labels.

Rules (see docs/DECISIONS.md D-04, D-15):
* Only explicit labels count. "Lady Hardinge Hospital" is a place name, not a
  women's label, so patterns match labels such as "(Women)" or "Ladies Shelter".
* A missing restrictive label never means "eligible": it means "unknown", and the
  volunteer is asked to confirm on the call.
* Wheelchair access is never inferred: not from a floor, and not from a
  "Handicapped" label either (a label for disabled people does not state step-free
  access, an accessible toilet or a usable bed). It stays "unknown" (D-45).
* De-addiction support is a requirement of the person who needs it: "yes" only when
  the shelter is labelled for de-addiction on a single-purpose building, otherwise
  "unknown" (D-44, fixes F4). A de-addiction-only or recovery shelter is unsuitable
  for people who don't need it. Illness is a note, never a suitability claim.
* The group stays together, so a shelter must suit every person.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class Verdict(str, Enum):
    YES = "yes"
    UNKNOWN = "unknown"
    NO = "no"


class Category(str, Enum):
    WOMAN = "woman"
    MAN = "man"
    TRANSGENDER = "transgender"
    GIRL = "girl"  # under 18
    BOY = "boy"  # under 18
    CHILD = "child"  # under 18, gender not disclosed
    NOT_DISCLOSED = "not_disclosed"  # adult, gender not disclosed


CHILDREN = {Category.GIRL, Category.BOY, Category.CHILD}
ADULTS = {Category.WOMAN, Category.MAN, Category.TRANSGENDER}


@dataclass(frozen=True)
class Person:
    category: Category
    wheelchair: bool = False
    deaddiction: bool = False
    unwell: bool = False


@dataclass(frozen=True)
class Labels:
    women: bool = False
    men: bool = False
    family: bool = False
    deaddiction: bool = False
    handicapped: bool = False
    recovery: bool = False
    mixed_floors: bool = False  # e.g. "(GF)-Handicapped, (FF & SF)-Children Drug Rehabilitation"


# Word-boundary matches: "Female" never matches \bmale\b and "Women" never \bmen\b.
# "Lady Hardinge Hospital" is a place, so "lady" only counts inside brackets. Gender and family
# words are only matched in label positions (see _label_text).
_WOMEN = re.compile(r"\b(?:women|ladies|female|mahila)\b|\(lady\)", re.I)
_MEN = re.compile(r"\b(?:men|male|gents)\b", re.I)
_FAMILY = re.compile(r"\bfamil(?:y|ies)\b", re.I)
_DEADDICTION = re.compile(r"drug addicts?|de-?addiction|drug rehabilitation", re.I)
_HANDICAPPED = re.compile(r"handicap", re.I)
_RECOVERY = re.compile(r"recovery shelter", re.I)
_MIXED = re.compile(r"\(G\.?F\.?\)\s*-", re.I)


_BRACKETED = re.compile(r"\(([^()]*)\)")


def _label_text(name: str) -> str:
    """The parts of a name that say who a shelter is for: bracketed text, "for X" at the end,
    "X Shelter", and a short tag after the last dash or comma or as the last word. Words inside a
    place name ("Ladies Park Road", "Women's College Road", "Family Court") are left out."""
    parts = _BRACKETED.findall(name)
    outside = re.sub(r"\s+", " ", _BRACKETED.sub(" ", name)).strip()
    parts += re.findall(r"\bfor\s+([a-z ]+)$", outside, flags=re.I)
    parts += re.findall(r"\b([a-z]+)\s+shelter\b", outside, flags=re.I)
    tail = re.split(r"[,\-]", outside)[-1].strip()
    if len(tail.split()) <= 2:
        parts.append(tail)
    parts += re.findall(r"([a-z]+)\s*$", outside, flags=re.I)
    return " | ".join(parts)


def labels_from_name(name: str) -> Labels:
    tags = _label_text(name)
    return Labels(
        women=bool(_WOMEN.search(tags)),
        men=bool(_MEN.search(tags)),
        family=bool(_FAMILY.search(tags)),
        deaddiction=bool(_DEADDICTION.search(name)),
        handicapped=bool(_HANDICAPPED.search(name)),
        recovery=bool(_RECOVERY.search(name)),
        mixed_floors=bool(_MIXED.search(name)),
    )


@dataclass(frozen=True)
class Check:
    subject: str  # e.g. "Women", "Children", "Wheelchair access"
    verdict: Verdict
    reason: str


@dataclass(frozen=True)
class Suitability:
    verdict: Verdict
    checks: tuple[Check, ...] = field(default_factory=tuple)

    @property
    def excluded_reason(self) -> str | None:
        return next((c.reason for c in self.checks if c.verdict is Verdict.NO), None)


_RANK = {Verdict.YES: 0, Verdict.UNKNOWN: 1, Verdict.NO: 2}


def _worst(verdicts: list[Verdict]) -> Verdict:
    return max(verdicts, key=_RANK.__getitem__)


_SUBJECT = {
    Category.WOMAN: "Women", Category.MAN: "Men", Category.TRANSGENDER: "Transgender people",
    Category.GIRL: "Children", Category.BOY: "Children", Category.CHILD: "Children",
    Category.NOT_DISCLOSED: "Gender not disclosed",
}


def _category_check(cat: Category, lab: Labels, group: list[Person]) -> Check:
    check = _label_check(cat, lab, group)
    if lab.mixed_floors and check.verdict is Verdict.NO:
        # A gender label on a mixed-floor shelter may describe one floor only (F-15): never exclude on it.
        return Check(check.subject, Verdict.UNKNOWN, "Different floors serve different groups. Ask when you call.")
    return check


def _label_check(cat: Category, lab: Labels, group: list[Person]) -> Check:
    has_child = any(p.category in CHILDREN for p in group)
    has_adult = any(p.category in ADULTS for p in group)
    subject = _SUBJECT[cat]
    ask = f"{subject}: not stated. Ask when you call."
    if lab.mixed_floors and not (lab.women or lab.men or lab.family):
        return Check(subject, Verdict.UNKNOWN, "Different floors serve different groups. Ask when you call.")
    if lab.women and lab.men:
        # Conflicting labels (F-15): the name does not say who is served where, so it excludes no one.
        return Check(subject, Verdict.UNKNOWN, "The label names both women and men. Ask when you call.")
    if lab.women:
        if cat is Category.WOMAN:
            return Check(subject, Verdict.YES, "Women: yes, by DUSIB label")
        if cat is Category.MAN:
            return Check(subject, Verdict.NO, "Women-only shelter")
        return Check(subject, Verdict.UNKNOWN, ask)
    if lab.men and not (lab.family and cat is not Category.MAN):  # "(Men) (Family)": family rules for the rest
        if cat is Category.MAN:
            return Check(subject, Verdict.YES, "Men: yes, by DUSIB label")
        if cat in (Category.WOMAN, Category.GIRL):
            return Check(subject, Verdict.NO, "Men-only shelter")
        return Check(subject, Verdict.UNKNOWN, ask)
    if lab.family:
        if cat in CHILDREN and has_adult:
            return Check(subject, Verdict.YES, "Children with family: yes, family shelter")
        if cat in (Category.WOMAN, Category.MAN) and has_child:
            return Check(subject, Verdict.YES, "Parents with children: yes, family shelter")
        return Check(subject, Verdict.UNKNOWN, ask)
    return Check(subject, Verdict.UNKNOWN, f"{subject}: the shelter's label doesn't say. Ask when you call.")


def assess(name: str, group: list[Person]) -> Suitability:
    """Suitability of the shelter called ``name`` for the whole group."""
    if not group:
        raise ValueError("group must contain at least one person")
    lab = labels_from_name(name)
    checks: dict[str, Check] = {}

    def add(c: Check) -> None:
        prev = checks.get(c.subject)
        if prev is None or _RANK[c.verdict] > _RANK[prev.verdict]:
            checks[c.subject] = c

    for p in group:
        add(_category_check(p.category, lab, group))
    if any(p.wheelchair for p in group):
        add(Check("Wheelchair access", Verdict.UNKNOWN,
                  "Wheelchair access: labelled for disabled people, but step-free access isn't stated. Ask when you call."
                  if lab.handicapped else "Wheelchair access: not stated. Floor level is not evidence."))
    if any(p.deaddiction for p in group):
        if lab.deaddiction and not lab.mixed_floors:
            add(Check("De-addiction support", Verdict.YES, "De-addiction support: yes, by DUSIB label"))
        elif lab.deaddiction:
            add(Check("De-addiction support", Verdict.UNKNOWN,
                      "De-addiction support: the label covers another floor or group. Ask when you call."))
        else:
            add(Check("De-addiction support", Verdict.UNKNOWN, "De-addiction support: not stated. Ask when you call."))
    if lab.deaddiction and not lab.mixed_floors and not any(p.deaddiction for p in group):
        add(Check("Purpose", Verdict.NO, "De-addiction shelter only"))
    if lab.recovery:
        add(Check("Purpose", Verdict.UNKNOWN if any(p.unwell for p in group) else Verdict.NO,
                  "Recovery shelter for people leaving hospital"))
    return Suitability(_worst([c.verdict for c in checks.values()]), tuple(checks.values()))
