"""Cross-check a parsed report against the totals DUSIB prints on the same page.

A snapshot is only published if every check passes; otherwise the previous
(last-known-good) snapshot stays current. Checks are deliberately strict: a
silent layout change must fail loudly rather than publish wrong numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from .parse import Report
from .sanitise import find_contact_residue

# A count filed more than this long after the page was generated is impossible.
_CLOCK_SKEW = timedelta(minutes=10)


@dataclass
class ValidationResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def timestamp_plausible(o, report: Report) -> bool:
    return o.observed_night <= o.reported_at.date() and o.reported_at <= report.page_generated_at + _CLOCK_SKEW


def _column(report: Report, index: int) -> list[int | None]:
    return [s.observations[index].count for s in report.shelters]


def validate_report(report: Report, sanitised_html: str | None = None) -> ValidationResult:
    res = ValidationResult()
    err = res.errors.append

    if len(report.nights) != 7:
        err(f"expected 7 nights, found {len(report.nights)}")
    elif any((b - a).days != 1 for a, b in zip(report.nights, report.nights[1:])):
        err("night columns are not consecutive dates")

    codes = [s.code for s in report.shelters]
    if len(set(codes)) != len(codes):
        err("duplicate shelter codes")

    total = report.type_summary.get("total")
    if total is None:
        err("missing overall summary")
        return res
    if len(report.shelters) != total.locations:
        err(f"parsed {len(report.shelters)} shelters, page says {total.locations}")
    if sum(s.capacity for s in report.shelters) != report.total_capacity:
        err("capacity sum differs from Occupancy Summary")
    if report.total_capacity != total.capacity:
        err("Occupancy Summary capacity differs from summary table")

    last_day, last_night = 12, 13  # column indices for the most recent night
    for shelter_type, summary in report.type_summary.items():
        if shelter_type == "total":
            continue
        rows = [s for s in report.shelters if s.shelter_type == shelter_type]
        nights = [s.observations[last_night].count for s in rows]
        days = [s.observations[last_day].count for s in rows]
        checks = {
            "locations": (len(rows), summary.locations),
            "capacity": (sum(s.capacity for s in rows), summary.capacity),
            "last night occupancy": (sum(c for c in nights if c is not None), summary.last_night_occupancy),
            "last night reporting": (sum(c is not None for c in nights), summary.last_night_reporting),
            "last day occupancy": (sum(c for c in days if c is not None), summary.last_day_occupancy),
            "last day reporting": (sum(c is not None for c in days), summary.last_day_reporting),
        }
        for name, (got, want) in checks.items():
            if got != want:
                err(f"{shelter_type}: {name} {got} != page {want}")

    for i in range(14):
        col = _column(report, i)
        if sum(c for c in col if c is not None) != report.column_occupancy[i]:
            err(f"column {i}: occupancy sum differs from page")
        if sum(c is not None for c in col) != report.column_reporting[i]:
            err(f"column {i}: reporting count differs from page")

    for s in report.shelters:
        if s.capacity < 0:
            err(f"{s.code}: negative capacity")
        for o in s.observations:
            if o.count is not None and o.count < 0:
                err(f"{s.code}: negative count")
            if o.count is not None and o.reported_at is None:
                res.warnings.append(f"{s.code} {o.observed_night} {o.period}: count without timestamp")
            if o.reported_at is not None and not timestamp_plausible(o, report):
                # One odd cell must not block publication: the pipeline treats it
                # as unknown (evidence ignores counts without a usable timestamp).
                res.warnings.append(f"{s.code} {o.observed_night} {o.period}: implausible report time")
        if s.nsid is None:
            res.warnings.append(f"{s.code}: no detail-page id")

    if report.page_generated_at > report.fetched_at + _CLOCK_SKEW:
        err("page claims to be generated after we fetched it")

    if sanitised_html is not None:
        for kind in find_contact_residue(sanitised_html):
            err(f"sanitised page still contains a {kind}")
    return res
