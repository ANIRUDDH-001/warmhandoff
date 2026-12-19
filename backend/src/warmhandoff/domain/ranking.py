"""Evidence tiers, shortlist, ranking and outcome. Pure and deterministic.

Ranking order (documented in the "Why this order?" panel):
  1. evidence group  A+room < B+room < A/B without room < no recent report
  2. suitability     confirmed by label < unknown
  3. travel time     shorter first (road time when available, else estimate)
  4. code            stable tie-break

Outcome:
  RECOMMEND      top option reported last night, had room for the group, label fits
  CONFIRM_FIRST  top option reported last night and had room, but suitability unknown
  ABSTAIN        no option reported last night with room (or the data is stale);
                 options are still listed, as the order in which to phone
"Last night" is relative to the clock, not the snapshot: if the newest report is
older than MAX_SNAPSHOT_AGE_DAYS, nothing is Tier A and the decision abstains.
Every outcome still requires a phone confirmation: counts describe a past night.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Protocol, Sequence

from .suitability import Category, Person, Suitability, Verdict, assess

IST = timezone(timedelta(hours=5, minutes=30))


class Tier(str, Enum):
    A = "reported_last_night"
    B = "earlier_reports_only"
    C = "no_recent_reports"


class Outcome(str, Enum):
    RECOMMEND = "recommend"
    CONFIRM_FIRST = "confirm_first"
    ABSTAIN = "abstain"


@dataclass(frozen=True)
class NightCount:
    observed_night: date
    count: int | None
    reported_at: datetime | None


@dataclass(frozen=True)
class ShelterFacts:
    code: str
    name: str
    shelter_type: str
    capacity: int | None
    lat: float | None
    lng: float | None
    nights: tuple[NightCount, ...]


@dataclass(frozen=True)
class Evidence:
    tier: Tier
    last_count: int | None
    last_night: date | None
    last_reported_at: datetime | None
    over_capacity_recently: bool
    had_room: bool | None  # room for the whole group on the last known night


MAX_SNAPSHOT_AGE_DAYS = 2  # at 01:00 on the 18th, the 16th is still the newest full night


def latest_reported_night(shelters: Sequence[ShelterFacts], decision_time: datetime) -> date | None:
    """Most recent night for which any count had been filed before ``decision_time``."""
    nights = [n.observed_night for s in shelters for n in s.nights
              if n.count is not None and n.reported_at is not None and n.reported_at <= decision_time]
    return max(nights, default=None)


def evidence(s: ShelterFacts, latest: date | None, decision_time: datetime, group_size: int) -> Evidence:
    known = sorted((n for n in s.nights if n.count is not None and n.reported_at is not None
                    and n.reported_at <= decision_time), key=lambda n: n.observed_night)
    if not known:
        return Evidence(Tier.C, None, None, None, False, None)
    last = known[-1]
    tier = Tier.A if latest is not None and last.observed_night >= latest else Tier.B
    if not s.capacity or s.capacity <= 0:  # missing or zero capacity: room can't be shown, never assumed
        return Evidence(tier, last.count, last.observed_night, last.reported_at, False, None)
    over = any(n.count > s.capacity for n in known if n.count is not None)
    had_room = (s.capacity - last.count) >= group_size
    return Evidence(tier, last.count, last.observed_night, last.reported_at, over, had_room)


@dataclass(frozen=True)
class Leg:
    meters: float
    seconds: float
    source: str  # "road" (Amazon Location) or "estimate" (straight line)


class Router(Protocol):
    def legs(self, origin: tuple[float, float], dests: list[tuple[float, float]]) -> list[Leg | None]: ...


# Delhi NCT bounding box (south, north, west, east). Coordinates outside it, or not finite, are treated as
# missing: the pipeline already nulls them, and ranking does not rely on that (F-10).
DELHI = (28.35, 28.95, 76.80, 77.40)


def in_delhi(lat: float | None, lng: float | None) -> bool:
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (lat, lng)):
        return False
    south, north, west, east = DELHI
    return south <= lat <= north and west <= lng <= east


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


class StraightLineRouter:
    """Fallback: straight line x 1.4 detour at 18 km/h night-time city speed."""

    def legs(self, origin, dests):
        out = []
        for d in dests:
            m = haversine_m(origin, d) * 1.4
            out.append(Leg(m, m / (18_000 / 3600), "estimate"))
        return out


@dataclass(frozen=True)
class Option:
    rank: int
    shelter: ShelterFacts
    suitability: Suitability
    evidence: Evidence
    straight_m: float
    leg: Leg

    @property
    def evidence_group(self) -> int:
        return _group(self.evidence)


def _group(e: Evidence) -> int:
    """0 reported last night with room, 1 earlier report with room, 2 no room, 3 silent."""
    if e.tier is Tier.A and e.had_room:
        return 0
    if e.tier is Tier.B and e.had_room:
        return 1
    if e.tier in (Tier.A, Tier.B):
        return 2
    return 3


def evidence_group(e: Evidence) -> int:
    """Public name for the ranking's evidence group (0 best .. 3 silent)."""
    return _group(e)


@dataclass(frozen=True)
class SetAside:
    shelter: ShelterFacts
    reason: str


@dataclass(frozen=True)
class Alternative:
    """A suitable shelter nearer than the first option, but with no report showing room last night."""
    shelter: ShelterFacts
    suitability: Suitability
    evidence: Evidence
    straight_m: float


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    options: tuple[Option, ...]
    set_aside: tuple[SetAside, ...]
    no_location: tuple[ShelterFacts, ...]
    latest_night: date | None
    decision_time: datetime
    routing: str  # "road", "estimate" or "mixed"
    notes: tuple[str, ...] = field(default_factory=tuple)
    unverified_nearby: tuple[Alternative, ...] = field(default_factory=tuple)


SHORTLIST = 8
MAX_STRAIGHT_M = 12_000
SHOW = 5
UNVERIFIED_SHOWN = 3


def is_general(group: Sequence[Person]) -> bool:
    """A general referral: adult men only, no wheelchair or de-addiction need. Every other group has a
    specific requirement and keeps the strong preference for shelters whose label says they suit it."""
    return bool(group) and all(p.category is Category.MAN and not p.wheelchair and not p.deaddiction for p in group)


def decide(
    shelters: Sequence[ShelterFacts],
    group: list[Person],
    pickup: tuple[float, float],
    decision_time: datetime,
    router: Router | None = None,
    suit_tolerance_m: float | None = None,
    excluded_codes: frozenset[str] = frozenset(),
) -> Decision:
    """``suit_tolerance_m`` switches on the group-aware hybrid for general referrals (see ``is_general``):
    rank by evidence then travel time, and put a shelter whose label explicitly suits the group first only
    if it is at most this many metres (straight line) further than the nearest shelter in the best evidence
    group. ``None`` keeps the original ranking for every group."""
    if decision_time.tzinfo is None:
        raise ValueError("decision_time must be timezone-aware")
    router = router or StraightLineRouter()
    latest = latest_reported_night(shelters, decision_time)
    today = decision_time.astimezone(IST).date()
    stale = latest is None or (today - latest).days > MAX_SNAPSHOT_AGE_DAYS
    fresh_night = None if stale else latest
    group_size = len(group)

    candidates: list[tuple[ShelterFacts, Suitability, float]] = []
    set_aside: list[SetAside] = []
    no_location: list[ShelterFacts] = []
    for s in shelters:
        if s.code in excluded_codes:
            continue
        suit = assess(s.name, group)
        if suit.verdict is Verdict.NO:
            set_aside.append(SetAside(s, suit.excluded_reason or "Not suitable"))
            continue
        if not in_delhi(s.lat, s.lng):
            no_location.append(s)
            continue
        d = haversine_m(pickup, (s.lat, s.lng))
        if d <= MAX_STRAIGHT_M:
            candidates.append((s, suit, d))

    # Shortlist before any paid routing call. Evidence and suitability are known
    # already, so order by them first and only then by straight-line distance:
    # eight full tents next door must not crowd out a shelter with room 3 km away.
    with_ev = [(s, su, d, evidence(s, fresh_night, decision_time, group_size)) for s, su, d in candidates]
    hybrid = suit_tolerance_m is not None and is_general(group)
    if hybrid:
        with_ev.sort(key=lambda c: (_group(c[3]), c[2], c[0].code))
        short = with_ev[:SHORTLIST]
        if short:  # make sure a labelled shelter within the tolerance is routed even if 8 nearer ones exist
            g0, ref = _group(short[0][3]), short[0][2]
            extra = next((c for c in with_ev[SHORTLIST:] if _group(c[3]) == g0 and c[1].verdict is Verdict.YES
                          and c[2] <= ref + suit_tolerance_m), None)
            if extra:
                short.append(extra)
    else:
        with_ev.sort(key=lambda c: (_group(c[3]), 0 if c[1].verdict is Verdict.YES else 1, c[2], c[0].code))
        short = with_ev[:SHORTLIST]

    legs: list[Leg | None] = []
    if short:
        try:
            legs = router.legs(pickup, [(s.lat, s.lng) for s, *_ in short])
        except Exception:
            legs = [None] * len(short)
    fallback = StraightLineRouter()
    options: list[Option] = []
    for index, (s, su, d, ev) in enumerate(short):
        leg = legs[index] if index < len(legs) else None
        leg = leg or fallback.legs(pickup, [(s.lat, s.lng)])[0]
        options.append(Option(0, s, su, ev, d, leg))

    if hybrid:
        options.sort(key=lambda o: (o.evidence_group, o.leg.seconds, o.shelter.code))
        if options:
            top_group = options[0].evidence_group
            ref = min(o.straight_m for o in options if o.evidence_group == top_group)
            labelled = [o for o in options if o.evidence_group == top_group and o.suitability.verdict is Verdict.YES
                        and o.straight_m <= ref + suit_tolerance_m]
            if labelled and options[0].suitability.verdict is not Verdict.YES:
                first = labelled[0]  # already in travel-time order
                options = [first] + [o for o in options if o is not first]
    else:
        options.sort(key=lambda o: (o.evidence_group, 0 if o.suitability.verdict is Verdict.YES else 1,
                                    o.leg.seconds, o.shelter.code))
    options = [Option(i + 1, o.shelter, o.suitability, o.evidence, o.straight_m, o.leg)
               for i, o in enumerate(options[:SHOW])]

    if not options or options[0].evidence_group != 0:
        outcome = Outcome.ABSTAIN
    elif options[0].suitability.verdict is Verdict.YES:
        outcome = Outcome.RECOMMEND
    else:
        outcome = Outcome.CONFIRM_FIRST
    sources = {o.leg.source for o in options}
    routing = sources.pop() if len(sources) == 1 else ("mixed" if sources else "estimate")
    notes = []
    if stale:
        notes.append("The latest DUSIB report is too old to say anything about tonight.")
    if any(p.unwell for p in group):
        notes.append("Someone is unwell. Tell the shelter when you call; for an emergency call 112.")
    if any(p.deaddiction for p in group):
        notes.append("De-addiction support requested. Ask the shelter what support is available.")
    shown = {o.shelter.code for o in options}
    first_m = options[0].straight_m if options else float("inf")
    unverified = sorted((c for c in with_ev if _group(c[3]) in (1, 3) and c[2] < first_m and c[0].code not in shown),
                        key=lambda c: (c[2], c[0].code))[:UNVERIFIED_SHOWN]
    return Decision(outcome, tuple(options), tuple(set_aside), tuple(no_location), latest,
                    decision_time, routing, tuple(notes),
                    tuple(Alternative(s, su, ev, d) for s, su, d, ev in unverified))
