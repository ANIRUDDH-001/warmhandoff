# Suitability review: reference-evaluator findings (18 Dec)

**Status:** review only. Production suitability, the current ranking (D-40) and the frozen replay results in `docs/RESULTS.md` are unchanged. Every recommended change below waits for the team's approval.

**About the evidence:** the reference evaluator (`backend/eval/reference.py`) and golden table were written by the same builder as production. They are automated cross-checks, **not human-verified ground truth**. They catch parser slips and code that departs from the written rules. They cannot catch a rule that all three get wrong, and DUSIB publishes no admission rules to check against.

## 1. Exact divergences

Census: 382 shelters × 8 group types. Only the two findings below differ from the reference in a way that changes anything for a volunteer.

### F4: a man who wants de-addiction support (genuine defect: claims a need is met without evidence)

| Code | DUSIB label (as published) | Group requirement | Production | Reference (spec §5.2) |
|---|---|---|---|---|
| 084 | Bangla Sahib for Male | man + wants de-addiction support | **yes** ("suits") | unknown |
| 101 | Jama Masjid (ii) Male | same | **yes** | unknown |
| 138 | Kali Mandir, Sector - 3 Rohini for Men | same | **yes** | unknown |
| 214 | Anand Vihar -1 (Male) | same | **yes** | unknown |
| 220 | Munirka near Masjid Sec.- 4, R. K. Puram (Men) | same | **yes** | unknown |

- **Why it happens.** `assess()` reads only one direction of de-addiction: a de-addiction-only shelter is ruled out for someone who doesn't need it. A person's own need adds no check, so the men's label alone gives "yes". The module docstring calls the need a "preference". The spec calls it a requirement that stays "eligible-unknown" unless the shelter is labelled for it.
- **Why it matters.** The verdict is the whole group's "suits". Through D-25 it makes the outcome **Recommend** instead of **Confirm first**. The volunteer is told the shelter suits the person when nothing says it offers de-addiction support. That breaks "missing suitability evidence stays unknown".
- **Not resolved by the test.** `test_reference.py` pins this case as `KNOWN = {("Bangla Sahib for Male", "man:deaddiction"): "unsafe"}`. That pin only records the defect; it does not fix it.

**Replay impact of the recommended fix** (counted on a copy, without changing the frozen results):

| | Dev (23 cases) | Test (21 cases) |
|---|---|---|
| Outcomes, current | 22 recommend, 1 confirm first | 20 recommend, 1 confirm first |
| Outcomes with fix | 10 recommend, 13 confirm first | 10 recommend, 11 confirm first |
| First contact changed | 20 | 18 |
| First contact had room that night (current → fixed) | 20 → 21 | 19 → 16 |

After the fix, every remaining Recommend goes to *Kotla Mubarakpur, Ground Floor, De-addiction (Men)*: the only shelter whose label covers both the gender and the need. Everywhere else the outcome becomes Confirm first.

On test, the first contact had room in 3 fewer cases. With 21 cases per split this signal is small and mixed (dev went up by 1). It is the cost of not over-claiming, not a ranking change. The order rule itself is unchanged: a label that fully suits still sorts first, so with the fix the labelled de-addiction shelter moves up. Other groups are unaffected: the change only applies when someone in the group wants de-addiction support.

### F5: a woman alone at a family shelter (intentionally conservative, not a defect)

| Code | DUSIB label | Group | Production | Reference (spec §5.2) |
|---|---|---|---|---|
| 113 | Jama Masjid ( iii ) Family | 1 woman | unknown | yes |
| 195 | Dwarka, Sector-3, Phase-III, Third Floor (Family) (Open on 16-03-2021) | 1 woman | unknown | yes |
| 197 | Geeta Colony, Third Floor (Family) (Open on 26-11-2020) | 1 woman | unknown | yes |
| 245 | Munirka (Family) (Adjoining NS Code No. 94 & 220) | 1 woman | unknown | yes |
| 254 | Sarai Kale Khan in Parking (Family) (New Open) | 1 woman | unknown | yes |
| 255 | Sarai Kale Khan in Parking (Family) (New Open) | 1 woman | unknown | yes |

A "Family" label says the shelter takes families. It does not say it takes a woman on her own. Here the spec, not production, assumes eligibility from a missing statement, which contradicts D-15. In the replay this moves 5 of 119 "1 woman" cases from Recommend to Confirm first. That costs one confirmation question, not a wrong referral.

### F1: a man at an unlabelled shelter (intentionally conservative, team decision D-15)

Production says "unknown"; spec §5.2 says eligible unless the shelter is labelled women-only or family-only. This covers most of the 732 conservative census verdicts. It is also why the current ranking favours "(Men)"-labelled shelters (RESULTS.md, D-40). It is not unsafe.

## 2. Contradictions between spec, decision log and code

| # | Topic | Spec | Decision log | Code | Recommended reconciliation |
|---|---|---|---|---|---|
| 1 | Man at unlabelled shelter | eligible | D-15: missing label = unknown | unknown | Amend spec §5.2 to follow D-15. No code change. |
| 2 | Woman alone at family shelter | eligible | D-15 | unknown | Amend spec §5.2: family label → yes for parents with children, unknown for adults alone. No code change. |
| 3 | De-addiction need | eligible-unknown unless labelled | D-04: constraints are evidence-based | silently "yes" (docstring: "preference") | **Fix code** to the spec (F4); update docstring; flip the pinned test to "0 unsafe". Needs approval. |
| 4 | Recommend threshold | "tier-A within 30 min" | D-25: tier A with room for the group | 12 km straight-line reach; no 30-min cap | Record the 12 km reach as a decision and amend the spec. Ranking unchanged. |
| 5 | Order | tier → no over-capacity → drive time → spare | D-25, D-40 keep the current ranking | evidence group → label fully suits → travel → code (over capacity on the last night already means "no room") | Amend the spec to the implemented order, which D-40 evaluated. |

## 3. Recommendations

1. **Fix F4 (recommended; needs your approval).** When anyone in the group wants de-addiction support and the shelter is not labelled for it, add a check: *"De-addiction support: not stated. Ask when you call."* (UNKNOWN). The shelter stays a candidate. The server-enforced confirmation (D-37) then applies automatically. Add golden rows for each of the 5 shelters. Drop the `KNOWN` pin so the suite requires 0 unsafe verdicts. Re-run the replay into a dated addendum; `RESULTS.md` stays frozen as the record of the evaluated version.
2. **Keep F1 and F5 as they are** (conservative by policy). Amend the spec to match D-15 rather than loosening production.
3. **Amend spec §5.2 and §5.4** to match decisions D-15, D-25, D-40 and the 12 km reach (contradictions 1, 2, 4, 5). This is documentation only; behaviour stays the same.
4. **UI wording follows the verdict, never the label alone**: "Label says: (Men)" is shown separately from "Suits this group: not confirmed: de-addiction support". This is already in the revised mockup.

## 4. What this review does not cover

- No human has reviewed the golden table. A teammate or shelter worker reading the 65 rows would be stronger evidence. It is optional and not required for this phase.
- Real admission practice can differ from labels in either direction. The app's answer to that is "confirm on the call", which these fixes preserve.
- Four retired labelling files remain in `backend/eval/labelling/` because a local safety hook blocks their deletion. They are unused.
