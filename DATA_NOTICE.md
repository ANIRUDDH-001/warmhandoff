# Data, map imagery and third-party notice

The [MIT licence](LICENSE) covers this repository's source code and the team's own documentation. **It does not cover the material listed below.** That material is included only so the tests, evaluations and documented results can be reproduced. We do not relicense it, and you should not reuse it outside that purpose without checking the owner's terms.

## Excluded from the MIT licence

| Path | What it is | Source and terms |
|---|---|---|
| `backend/tests/fixtures/occupancy-2026-12-17.sanitised.html` | A copy of DUSIB's public occupancy report for 17 Dec 2026, with caretaker names and phone numbers removed | Delhi Urban Shelter Improvement Board (DUSIB), [delhishelterboard.in/occupancy-report](https://www.delhishelterboard.in/occupancy-report/). The site states "© Delhi Shelter. All rights reserved" and publishes no open-data licence. |
| `backend/eval/data/*.json` | Two parsed snapshots of that report (counts, capacities, report times; no names or phone numbers) | Derived from DUSIB data; same terms. |
| `backend/eval/golden_suitability.csv` and `backend/eval/labelling/cases_*.md` | Shelter names and labels quoted from DUSIB, with the team's own labelling | The team's labelling is MIT; the shelter names and labels are DUSIB's. |
| `backend/src/warmhandoff/data/coords.json`, entries with `"source": "dusib"` or `"dusib_swapped"` | Shelter coordinates from DUSIB's shelter detail pages, normalised by us | DUSIB; same terms. |
| `backend/src/warmhandoff/data/coords.json`, entries with `"source": "geocoded"` | Positions looked up once with Amazon Location Service `Geocode` using `IntendedUse="Storage"` | Location Data provided through Amazon Location Service and its data providers ([attribution](https://docs.aws.amazon.com/location/latest/developerguide/data-attribution.html)). It is subject to the [AWS Service Terms, section 82](https://aws.amazon.com/service-terms/), which permit stored geocodes and forbid placing Location Data under open-source or open-database terms. These entries are therefore **not** offered under the MIT licence. |
| `docs/*screenshots/*.png` | Screenshots of the app | The team's interface is MIT. The map imagery in the screenshots is © AWS and HERE (Amazon Location Service), and the counts shown are DUSIB data. |

No file in this repository holds personal data about people seeking shelter. Every case in the tests and evaluations is fictional.

## Used at runtime, not stored here

- **Map tiles and road travel times:** Amazon Location Service. The map always shows its provider attribution, and the app's About page links to the [data attribution page](https://docs.aws.amazon.com/location/latest/developerguide/data-attribution.html).
- **Occupancy data:** fetched from DUSIB's public report at most every 3 hours, as a single request, and sanitised before storage.

## Software dependencies

Dependencies are installed from npm and PyPI under their own licences; none is vendored here. The map renderer is [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) (BSD-3-Clause). The interface uses system fonts only.

## Questions or removal requests

Open an issue on this repository. We will remove or replace third-party material on request from its owner.
