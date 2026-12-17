"""Hand-specified expected suitability (eval/golden_suitability.csv) and helpers to read it."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from reference import RefPerson

GOLDEN = Path(__file__).parent / "golden_suitability.csv"


def parse_group(spec: str) -> tuple[RefPerson, ...]:
    """'woman+child', 'man:wheelchair', 'man:deaddiction', '2men', 'man+woman+child'."""
    out = []
    for part in spec.split("+"):
        n = 1
        if part[0].isdigit():
            n, part = int(part[0]), part[1:]
            part = part.rstrip("s") if part.endswith("men") is False else part.replace("men", "man")
        cat, _, need = part.partition(":")
        out += [RefPerson(cat, wheelchair=need == "wheelchair", deaddiction=need == "deaddiction")] * n
    return tuple(out)


@dataclass(frozen=True)
class GoldenRow:
    name: str
    group: str
    acceptable: frozenset[str]
    why: str


def golden() -> list[GoldenRow]:
    with GOLDEN.open(encoding="utf-8") as f:
        return [GoldenRow(r["name"], r["group"], frozenset(r["acceptable"].split("|")), r["why"]) for r in csv.DictReader(f)]
