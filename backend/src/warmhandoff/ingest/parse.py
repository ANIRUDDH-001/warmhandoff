"""Parse the (sanitised) DUSIB occupancy report into typed records.

Four times are kept apart:
  observed_night     the date the count describes (column header date)
  reported_at        when the shelter filed that count (cell tooltip), IST
  page_generated_at  "Report Last Updated on ..." in the page header, IST
  fetched_at         when we downloaded the page (supplied by the caller), UTC

A count of "NA" (or an empty cell) is ``None``: unknown, never zero.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser

IST = timezone(timedelta(hours=5, minutes=30))

SECTION_TYPES = {
    "RCC BUILDING": "rcc",
    "PORTA CABIN": "porta_cabin",
    "SPECIAL DRIVE": "special_drive",
    "TEMPORARY BUILDING": "temporary",
    "TENT": "tent",
    "SUMMER SHELTERS": "summer",
}


class ParseError(ValueError):
    """The page does not have the structure we expect."""


@dataclass(frozen=True)
class Observation:
    observed_night: date
    period: str  # "day" or "night"
    count: int | None
    reported_at: datetime | None


@dataclass(frozen=True)
class Shelter:
    code: str
    serial: int
    nsid: int | None
    name: str
    shelter_type: str
    capacity: int
    observations: tuple[Observation, ...]

    def night(self, d: date) -> Observation | None:
        return next((o for o in self.observations if o.period == "night" and o.observed_night == d), None)


@dataclass(frozen=True)
class TypeSummary:
    locations: int
    capacity: int
    last_day_occupancy: int
    last_night_occupancy: int
    last_day_reporting: int
    last_night_reporting: int


@dataclass(frozen=True)
class Report:
    page_generated_at: datetime
    fetched_at: datetime
    nights: tuple[date, ...]
    shelters: tuple[Shelter, ...]
    type_summary: dict[str, TypeSummary]
    column_occupancy: tuple[int, ...]  # 14 values, day/night alternating
    column_reporting: tuple[int, ...]
    total_capacity: int
    section_totals: dict[str, tuple[int, ...]] = field(default_factory=dict)  # capacity + 14 values


@dataclass
class _Cell:
    text: str = ""
    title: str | None = None
    nsid_serial: int | None = None


class _TableReader(HTMLParser):
    """Collect every table row as a list of cells, tolerating unclosed tags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[_Cell]] = []
        self.nsid_by_serial: dict[int, int] = {}
        self._row: list[_Cell] | None = None
        self._cell: _Cell | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "tr":
            self._close_row()
            self._row = []
        elif tag in ("td", "th"):
            self._close_cell()
            if self._row is None:
                self._row = []
            self._cell = _Cell()
        elif tag == "span" and self._cell is not None and a.get("title") and self._cell.title is None:
            self._cell.title = a["title"]
        elif tag == "a" and self._cell is not None:
            m = re.search(r"spop\((\d+)\)", a.get("onclick") or "")
            if m:
                self._cell.nsid_serial = int(m.group(1))
        elif tag == "div":
            m = re.fullmatch(r"sp(\d+)", a.get("id") or "")
            if m and a.get("data-nsid"):
                self.nsid_by_serial[int(m.group(1))] = int(a["data-nsid"])
        elif tag == "table":
            self._close_row()

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th"):
            self._close_cell()
        elif tag in ("tr", "table"):
            self._close_row()

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.text += data

    def _close_cell(self) -> None:
        if self._cell is not None and self._row is not None:
            self._cell.text = re.sub(r"\s+", " ", self._cell.text.replace("\xa0", " ")).strip()
            self._row.append(self._cell)
        self._cell = None

    def _close_row(self) -> None:
        self._close_cell()
        if self._row:
            self.rows.append(self._row)
        self._row = None


_GENERATED = re.compile(r"Report Last Updated on\s+\w+,\s*(\d{1,2} \w{3}, \d{4}) at (\d{1,2}:\d{2}:\d{2} [ap]m)", re.I)
_REPORTED = re.compile(r"On (\d{2}/\d{2}/\d{4})\s*At (\d{1,2}:\d{2}:\d{2} [ap]m)", re.I)
_INT = re.compile(r"^\d+$")


def _ist(day: str, fmt_day: str, clock: str) -> datetime:
    return datetime.strptime(f"{day} {clock.lower()}", f"{fmt_day} %I:%M:%S %p").replace(tzinfo=IST)


def _count(text: str) -> int | None:
    t = text.strip()
    if t == "" or t.upper() == "NA":
        return None
    if not _INT.match(t):
        raise ParseError(f"unexpected count cell ({len(t)} characters)")  # never echo page text (D-76)
    return int(t)


def _first_int(text: str) -> int:
    m = re.match(r"\d+", text.strip())
    if not m:
        raise ParseError(f"expected a number ({len(text.strip())} characters)")
    return int(m.group(0))


def parse_report(html: str, fetched_at: datetime) -> Report:
    """Parse a sanitised occupancy page. Raises ParseError on structural surprises."""
    if fetched_at.tzinfo is None:
        raise ParseError("fetched_at must be timezone-aware")
    m = _GENERATED.search(html)
    if not m:
        raise ParseError("page generation time not found")
    page_generated_at = _ist(m.group(1), "%d %b, %Y", m.group(2))

    reader = _TableReader()
    reader.feed(html)
    reader.close()
    rows = [[c for c in r] for r in reader.rows]

    nights: tuple[date, ...] | None = None
    section: str | None = None
    shelters: list[Shelter] = []
    section_totals: dict[str, tuple[int, ...]] = {}
    type_summary: dict[str, TypeSummary] = {}
    column_occupancy: tuple[int, ...] | None = None
    column_reporting: tuple[int, ...] | None = None
    total_capacity: int | None = None
    in_summary_table = False

    for cells in rows:
        texts = [c.text for c in cells]
        if len(texts) >= 11 and texts[0] == "S.No." and texts[1] == "NS Code":
            nights = tuple(datetime.strptime(t, "%d/%m/%Y").date() for t in texts[4:11])
            continue
        if len(texts) == 1 and texts[0].upper() in SECTION_TYPES:
            section = SECTION_TYPES[texts[0].upper()]
            continue
        if texts and texts[0] == "Shelter Homes Type":
            in_summary_table = True
            continue
        if in_summary_table and len(texts) >= 7:
            key = texts[0].upper()
            nums = [_first_int(t) for t in texts[1:7]]
            if key in SECTION_TYPES:
                type_summary[SECTION_TYPES[key]] = TypeSummary(*nums)
            elif key == "TOTAL":
                type_summary["total"] = TypeSummary(*nums)
            continue
        if len(texts) >= 18 and texts[2] == "Total" and section:
            section_totals[section] = tuple(_first_int(t) for t in texts[3:18])
            continue
        if len(texts) >= 18 and texts[2] == "Occupancy Summary":
            total_capacity = _first_int(texts[3])
            column_occupancy = tuple(_first_int(t) for t in texts[4:18])
            continue
        if len(texts) >= 18 and texts[2] == "Report Received":
            column_reporting = tuple(_first_int(t) for t in texts[4:18])
            continue
        if len(texts) >= 18 and _INT.match(texts[0]) and _INT.match(texts[1]):
            if nights is None or section is None:
                raise ParseError("shelter row before header or section")
            serial = int(texts[0])
            obs: list[Observation] = []
            for i, cell in enumerate(cells[4:18]):
                night = nights[i // 2]
                period = "day" if i % 2 == 0 else "night"
                count = _count(cell.text)
                reported_at = None
                if count is not None and cell.title:
                    rm = _REPORTED.search(cell.title)
                    if rm:
                        reported_at = _ist(rm.group(1), "%d/%m/%Y", rm.group(2))
                obs.append(Observation(night, period, count, reported_at))
            name_serial = cells[2].nsid_serial or serial
            shelters.append(
                Shelter(
                    code=texts[1],
                    serial=serial,
                    nsid=reader.nsid_by_serial.get(name_serial),
                    name=texts[2],
                    shelter_type=section,
                    capacity=_first_int(texts[3]),
                    observations=tuple(obs),
                )
            )

    if nights is None:
        raise ParseError("column header with dates not found")
    if column_occupancy is None or column_reporting is None or total_capacity is None:
        raise ParseError("occupancy summary rows not found")
    if "total" not in type_summary:
        raise ParseError("summary table not found")
    return Report(
        page_generated_at=page_generated_at,
        fetched_at=fetched_at.astimezone(timezone.utc),
        nights=nights,
        shelters=tuple(shelters),
        type_summary=type_summary,
        column_occupancy=column_occupancy,
        column_reporting=column_reporting,
        total_capacity=total_capacity,
        section_totals=section_totals,
    )
