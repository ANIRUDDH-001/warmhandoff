"""Remove personal contact details from the DUSIB occupancy page.

The public page embeds, for every shelter, a hidden popup (``<div id="spN">``)
listing the managing agency, caretaker names and phone numbers. It also names
the reporting operator in each count's tooltip ("Reported by X On ...").

We keep only what the product needs. Each popup is replaced by an empty marker
that still carries the shelter's detail-page id (``nsid``), and the tooltip keeps
the timestamp but loses the reporter. Nothing downstream ever sees the raw page:
the ingest Lambda sanitises in memory before storing or logging anything.
"""

from __future__ import annotations

import re

# A popup: <div id="sp16" style="display:none"> ... </table> ... </div> </div>
# (?!\s*</div>) skips popups that were already emptied, so sanitise() is idempotent
# and can never swallow the page between an empty popup and a later table.
_POPUP = re.compile(r'<div id="sp(\d+)"(?![^>]*data-nsid)[^>]*>(?!\s*</div>).*?</table>.*?</div>\s*</div>', re.S)
_NSID = re.compile(r"ns-detail\.php\?nsid=(\d+)")
_REPORTED_BY = re.compile(r"Reported by\s+[^\"<]*?\s+On\s+", re.I)
_SCRIPT = re.compile(r"<script\b.*?</script>", re.S | re.I)

# Indian mobile numbers (optionally +91 / 0 prefixed) and Delhi landlines.
PHONE_PATTERNS = (
    re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{9}(?!\d)"),
    re.compile(r"(?<!\d)0?11[\s-]?\d{8}(?!\d)"),
)


class SanitiseError(ValueError):
    """The page could not be made safe to store."""


# Defence in depth (F-08): structural stripping removes names and contacts DUSIB shows today; these residue
# checks fail the run closed if a layout change ever lets an email address or a reporter name through.
# Asset names such as sprites@2x.png are not addresses.
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?!(?:png|jpe?g|gif|svg|webp|css|js)\b)[A-Za-z]{2,}")
_REPORTER_RESIDUE = re.compile(r"reported\s+by\b", re.I)


def find_contact_residue(text: str) -> list[str]:
    """Kinds of personal detail still present after sanitising (never the values themselves)."""
    kinds = []
    if find_phone_numbers(text):
        kinds.append("phone number")
    if EMAIL.search(text):
        kinds.append("email address")
    if _REPORTER_RESIDUE.search(text):
        kinds.append("reporter name")
    return kinds


def _replace_popup(match: re.Match[str]) -> str:
    serial = match.group(1)
    nsid = _NSID.search(match.group(0))
    attr = f' data-nsid="{nsid.group(1)}"' if nsid else ""
    return f'<div id="sp{serial}"{attr}></div>'


def sanitise(html: str) -> str:
    """Return the page with contact popups and reporter names removed.

    Raises SanitiseError if anything that looks like a phone number survives,
    so a layout change on DUSIB's side can never leak contacts into storage.
    """
    out = _POPUP.sub(_replace_popup, html)
    out = _SCRIPT.sub("", out)
    out = _REPORTED_BY.sub("Reported On ", out)
    leaks = find_phone_numbers(out)
    if leaks:
        raise SanitiseError(f"{len(leaks)} phone-number-like strings remain after sanitising")
    residue = find_contact_residue(out)
    if residue:
        raise SanitiseError("contact residue after sanitising: " + ", ".join(residue))
    return out


def find_phone_numbers(text: str) -> list[str]:
    """All phone-number-like substrings in ``text`` (used for leak checks)."""
    found: list[str] = []
    for pattern in PHONE_PATTERNS:
        found.extend(pattern.findall(text))
    return found
