"""F-08: sanitising fails closed on any contact residue, not only phone numbers. The adversarial pages below
imitate layout changes DUSIB could make; none may reach storage, and errors never echo the value found."""
from __future__ import annotations

from pathlib import Path

import pytest

from warmhandoff.ingest import pipeline
from warmhandoff.ingest.parse import parse_report
from warmhandoff.ingest.sanitise import SanitiseError, find_contact_residue, sanitise
from warmhandoff.ingest.validate import validate_report

FIXTURE = Path(__file__).parent / "fixtures" / "occupancy-2026-12-17.sanitised.html"

LEAKS = [
    ("email in a tooltip", '<span title="Contact ram.kumar@example.org On 17/12/2026">13</span>', "email address"),
    ("email in plain text", "<p>caretaker: s_devi+dusib@mail.example.co.in</p>", "email address"),
    ("reporter without On", '<span title="Reported by Ram Kumar at 17/12/2026 11:14">13</span>', "reporter name"),
    ("reporter with colon", "<td>Reported  by: Sunita</td>", "reporter name"),
    ("reporter across a line break", "<td>REPORTED\nBY Sunita</td>", "reporter name"),
]


@pytest.mark.parametrize("label,page,kind", LEAKS, ids=[x[0] for x in LEAKS])
def test_sanitise_refuses_contact_residue(label, page, kind):
    with pytest.raises(SanitiseError) as e:
        sanitise(page)
    assert kind in str(e.value)
    for secret in ("ram.kumar", "s_devi", "Ram Kumar", "Sunita"):
        assert secret not in str(e.value)  # the error is logged; it must not carry the personal detail


@pytest.mark.parametrize("label,page,kind", LEAKS, ids=[x[0] for x in LEAKS])
def test_validate_rejects_residue_even_if_sanitise_was_bypassed(label, page, kind):
    report = parse_report(FIXTURE.read_text(encoding="utf-8"), pipeline.datetime(2026, 12, 17, 8, 30,
                                                                                  tzinfo=pipeline.timezone.utc))
    result = validate_report(report, page)
    assert not result.ok and any(kind in e for e in result.errors)


@pytest.mark.parametrize("text", [
    '<img src="/img/sprites@2x.png">', "<link href='icons@3x.svg'>", "url(bg@2x.webp)",
    "Reported On 17/12/2026 At 11:14:43 am", "<p>reported occupancy by night</p>",
])
def test_ordinary_markup_is_not_residue(text):
    assert find_contact_residue(text) == []
    assert sanitise(text)


def test_real_page_has_no_residue_and_still_passes():
    html = FIXTURE.read_text(encoding="utf-8")
    assert find_contact_residue(html) == []
    assert sanitise(html) == html  # already-sanitised fixture is a fixed point
