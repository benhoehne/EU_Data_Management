# G2-prep - matching gap analysis (investigation and proposal only)

Branch `agent/G2-prep`. No matching rule, threshold or config value was changed. Code change: one
`xfail` test (plus two passing control tests) in `sync/tests/test_matching.py`. The owner decides at G2.

## Finding
Two proposals with the **same PI** in the **same call**, one with a portal number, **title changed**:
no suggestion (seen in the G7 rehearsal, observation 1).

## Cause (exact)
`sync/src/portal_sync/services/matching.py`, `_proposal_pair`:
- L144 `no_numbers = not left.source_number and not right.source_number`: false as soon as one record has a number.
- L145 `swapped`: only true if one record is *new* and the other *not seen* in the latest proposal import run
  (`_lifecycle`, L119-135). A retitled proposal that keeps its `source_key` is neither, so no rescue.
- L150 `if (swapped or no_numbers) and ctx_match` -> `same_proposal`: not taken.
- L152 `elif ctx_match and similar and not different_call` -> `duplicate`: `similar` (L142) needs
  `max(title_similarity, acronym_similarity) >= 0.6` (`MatchingConfig.min_title_similarity`, config.py L127).
  A changed title (and a changed acronym) fails it.
- L154 `resubmission`: needs `different_call`; not the case.
- L156-157 `else: return None` -> the pair is dropped.

So the rule is "once a number exists, same PI is not enough; the pair must also look alike". The reason for the
rule (two numbered proposals of one PI are usually different submissions) also hits the one-numbered case.

## What is NOT the cause
- Call grouping (L223-233) only restricts the **no-PI** pairs. PI-equal pairs come from `by_pi` (L217-221,
  `combinations` inside each PI group) regardless of call, so the speed change did not drop this pair.
- No number-based exclusion in `generate_candidates` or `link_by_number` (links.py links proposals to projects only).
- The PI-different exclusion (L147) and the score floor (`min_score` 0.5, L213) are not involved: the pair never
  reaches scoring. (If it did: 0.40 PI + 0.20 same call + ~0 title = about 0.6, above the floor.)
- Acronym helps: if the acronym stayed equal, `similar` is true and the pair becomes `duplicate`. The gap needs
  title AND acronym to change (or both below 0.6).

## Reproduction
`sync/tests/test_matching.py`, end of file:
- `test_same_pi_same_call_one_numbered_title_changed_gets_suggestion`: `xfail(strict=True)` (reason points here).
  Strict: it will fail loudly (XPASS) the day the rule is changed, so the marker must then be removed.
- Controls (passing): same pair with similar title gives `duplicate`; same pair without any number gives `same_proposal`.

## Options
Costs below: all options only touch pairs already inside one PI group, so speed is unaffected (no new pair
enumeration; ~2,000 proposals, PI groups are tiny, work stays O(sum of group size squared)).

**A. Keep current behaviour.** Document it; rely on users to start a manual match (`create_match`) for renamed
drafts. + No extra review load, no wrong suggestions. - Real drafts that got a number at submission and a new
title are silently missed; users must know the pair exists. Cheap to revisit after G2 with real data.

**B. Suggest when exactly one record has a number, PI equal, same call (title ignored).** New rule branch
before L156: `ctx_match and same_call and exactly_one_number` -> `same_proposal`, with a lower score
(e.g. cap below the other `same_proposal` scores) and evidence flag `title_changed: true` so the app can show it
as weaker. + Catches the finding; wrong-suggestion risk is small because exactly one number means they cannot be
two different submissions of the same draft stage. - Risk: a PI with a numbered submitted proposal and a separate
new draft in the same call (different topic) gets a false suggestion; mitigate by also requiring same topic or
a missing topic on either side, at the price of missing some pairs. Extra review items: about one per renamed
numbered proposal with a PI entered.

**C. Hint instead of candidate.** Same condition as B, but no `match_candidates` row; list the pairs in the
identity/matching report ("same PI, same call, title differs - review") and let users create the match manually.
+ No wrong suggestion lands in the app queue, no schema/contract change. - Needs a human to read the report;
suggestions are not in the Explorer's review list, so more likely to be overlooked. Middle ground if the owner
wants evidence from real data first.

Not proposed: dropping the similarity requirement for pairs where both have numbers (two distinct numbers are
distinct submissions; this would produce many false pairs for PIs with several proposals per call).

## Recommendation
Option B with the same-topic guard, with the score capped so these appear last in the review list; or C if the
owner prefers real-data evidence before widening the queue. Either needs one threshold/rule decision at G2.
Also decide: is a changed title with the same PI in a **different** call (resubmission, L154) intended to
require similarity? It has the same shape of gap.

## Tests
From `sync/` with `PYTHONPATH=<worktree>/sync/src` (portal_sync imported from the worktree): `pytest` all green
(1 new xfail, 2 new passing controls), `ruff check .` clean.

## Decisions for the owner (G2)
Choose A, B or C above; if B, the topic guard and the score cap.
