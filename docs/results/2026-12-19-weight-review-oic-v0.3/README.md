# Composite weight review: do the default weights rank segments as the reviewer does? (PAR-210)

The overall score of a segment is a weighted mean of its layers (PAR-195, ADR 0014):
0.5 × MQM (L4) + 0.3 × terminology (L2) + 0.2 × COMET (L3). A failed critical gate (L1)
caps the score at 0. This review asks whether those default weights rank segments the
way the reviewer ratings of the judge calibration (PAR-205) do, and whether another
weighting clearly does better.

> **Status: reported (2026-12-19). Decision: keep the defaults.** The setup and the
> reading rule were committed before any composite was compared with the reviewer
> ratings (commit 5b0985d). One departure, found before computing, is recorded below it
> (6c11f69). See [Result](#result).

## Setup

- **Segments:** the 30 segments of the PAR-205 sample
  ([`../2026-12-06-judge-calibration-oic-v0.3/`](../2026-12-06-judge-calibration-oic-v0.3/README.md)).
  They are outputs of the tuning baseline run `20261128T030631Z` on
  `oic-insurance-acts@0.3`: 15 per direction, 10 of them `full`.
- **Reviewer ratings:** that folder's `annotations.jsonl`.
  - en→th was graded by the project's owner: a self-review, not an independent or
    native review.
  - th→en was graded by Opus 5.5, the L4 judge's own model, at the owner's request. It
    is not a human review.
- **Layers per segment, all from one scorer state:**
  - **L1 gates and L2 terminology:** re-scored with the current scorer, on a copy of the
    run folder, with `eval-score --no-critic` (no model call). The stored scorecards
    predate PAR-224 (facts gate dates) and PAR-225 (L2 counts the labels).
  - **L3 COMET and L4 MQM:** taken from the run's stored `scorecards.jsonl`. L4 is the
    mean of 3 judge runs (`critique.v2`, Opus 5.5). PAR-224 and PAR-225 changed neither
    layer.
- **Composite:** computed by the scorer's own rule, `scoring.aggregate.weighted_mean`. A
  layer that did not run gives its weight to the others in proportion. A failed gate caps
  the score at `scoring_critical_cap` (0). Only the weights change. The aggregation rule
  stays as PAR-188 defines it.

## How the result will be read (fixed before computing)

**Weightings compared** (MQM / terminology / COMET):

| Name | MQM | Terminology | COMET | Why |
|---|---|---|---|---|
| `default` | 0.5 | 0.3 | 0.2 | the current default |
| `equal` | 1/3 | 1/3 | 1/3 | no layer preferred |
| `mqm_heavy` | 0.7 | 0.2 | 0.1 | more trust in the judge |
| `mqm_only` | 1.0 | 0 | 0 | the judge alone |
| `terminology_heavy` | 0.3 | 0.5 | 0.2 | more trust in the glossary check |
| `metric_heavy` | 0.3 | 0.2 | 0.5 | more trust in COMET |
| `no_judge` | 0 | 0.6 | 0.4 | the deterministic and metric layers only |

**Measures**, per weighting:

- **Primary:** Spearman's ρ between the composite and the reviewer's MQM.
  - The reviewer's MQM uses the judge's formula, as in PAR-205.
  - Ties take their mean rank.
  - 95% percentile bootstrap interval over segments: 2,000 resamples, seed 20261206.
- **Against the default:** the paired difference ρ(weighting) − ρ(`default`), with its
  95% bootstrap interval. Both ρ are computed on the same resampled segments.
- **Secondary:** how well the composite separates accepted from rejected segments.
  - This is the AUC: the chance that a random accepted segment scores above a random
    rejected one, with ties counted as half.
  - It is reported, not used to decide.

**Decision rule**, applied to **en→th only** (15 segments, graded by the owner):

- **Change the default** to a weighting only if both hold:
  - its ρ is at least **0.15** above `default`'s;
  - the 95% interval of the paired difference excludes 0.
- If more than one weighting qualifies, choose the one with the highest ρ.
- Otherwise **keep the defaults**.
- **th→en and the pooled 30 are reported as supplementary and never decide.**
  - The th→en grades come from the judge's own model, which favours MQM-heavy weightings
    for that reason alone.
  - The pooled 30 mixes the two reviewers.

**What is known before computing.** These facts come from the PAR-205 report, read
before this rule was written:

- **Every en→th reviewer error is the same one:** one `locale/minor` for Arabic digits
  in Thai.
  - So the en→th reviewer MQM is 100 for an accepted segment.
  - For a rejected one it is 100 minus a length-dependent penalty.
  - Any weighting is therefore ranked on how well it tracks one style point and segment
    length. This rating is weak ground truth for a weight decision.
- **The judge's ρ against the reviewer is 0.65 in en→th.** That is `mqm_only` before
  the cap, so MQM-heavy weightings start close to it.
- **15 segments give wide intervals.** A difference of 0.15 in ρ is unlikely to have an
  interval that excludes 0. The expected outcome is to keep the defaults, which the
  ticket prefers unless the difference is clear.

## Departure from the plan

Found while checking the inputs, before any correlation was computed.

- **The composite is computed from the item's layers, not per scoring unit.** The scorer
  computes an overall score for each scoring unit and takes the item's overall as their
  word-weighted mean (`scoring/scorer.py`). `scorecards.jsonl` keeps only the item-level
  layers. So the composite here, `weighted_mean` of the item's MQM, terminology and COMET
  with the cap, is the scorer's formula applied to whole items.
- **How far that is from the scorer.** With the default weights and the stored layers,
  it equals the stored `overall` for 21 of the 30 segments. The other 9 are items with
  more than one scoring unit, and they differ by:
  - 4.4 points (s26), 3.3 (s09), 1.8 (s24) and 1.2 (s03);
  - under 0.5 for the other five.
- **Why not per unit.** That would need each unit's L4 score, which only a new critic run
  gives (paid). It would also be a new judge draw, not the one the reviewer was compared
  with.
- **What follows.** Every weighting, the default included, is computed the same way, so
  they compare fairly with each other. As a check, the write-up also gives the ρ of the
  stored `overall` (the scorer's real default score) next to the recomputed `default`.
  That check does not decide anything.

A weight change would change every composite score. Runs scored with different weights
do not compare: the regression gate refuses them, and the experiment record keeps the
weights.

## Result

Computed with `judge-calibration weights` (`weights.json`). The L1 gates and L2 come
from the current scorer. One segment is capped by a failed gate: s15 (`google`, en→th,
facts).

**en→th (deciding; graded by the owner, a self-review; 15 segments, 6 accepted)**

| Weighting | MQM / term / COMET | Spearman | 95% interval | vs `default` | 95% interval | AUC accept |
|---|---|---|---|---|---|---|
| **`default`** | 0.5 / 0.3 / 0.2 | **0.61** | [0.08, 0.95] | — | — | 0.81 |
| `equal` | ⅓ / ⅓ / ⅓ | 0.61 | [0.07, 0.94] | −0.01 | [−0.06, 0.00] | 0.81 |
| `mqm_heavy` | 0.7 / 0.2 / 0.1 | 0.58 | [0.03, 0.93] | −0.04 | [−0.16, 0.00] | 0.78 |
| `mqm_only` | 1 / 0 / 0 | 0.57 | [0.02, 0.92] | −0.04 | [−0.33, +0.18] | 0.75 |
| `terminology_heavy` | 0.3 / 0.5 / 0.2 | 0.61 | [0.08, 0.95] | 0.00 | [0.00, 0.00] | 0.81 |
| `metric_heavy` | 0.3 / 0.2 / 0.5 | 0.60 | [0.06, 0.91] | −0.02 | [−0.12, 0.00] | 0.81 |
| `no_judge` | 0 / 0.6 / 0.4 | 0.45 | [−0.07, 0.79] | −0.16 | [−0.48, +0.06] | 0.74 |

**Decision: keep the defaults.**

- No weighting gains on `default`, let alone the 0.15 the rule asks for.
- Four weightings rank these segments almost or exactly as `default` does: `equal`,
  `terminology_heavy`, `metric_heavy` and `mqm_heavy`.
  - In en→th, terminology is 100 or did not run on every segment except s15, which is
    capped anyway. So shifting weight onto terminology changes no rank.
  - COMET spans only 86 to 96. MQM, 67 to 100, does almost all the ranking under any
    weighting that keeps it.
- **Dropping the judge (`no_judge`) is the only clearly worse direction,** at −0.16. Its
  interval still includes 0.
- `mqm_only` (0.57) is below the judge's 0.65 from PAR-205 because of the cap. The
  composite pins s15 at 0, while the judge's own MQM ranks it among the rest.

**Supplementary, never deciding:**

| Weighting | th→en ρ (graded by Opus 5.5, LLM) | Pooled 30 ρ (mixed reviewers) |
|---|---|---|
| `default` | 0.58 [0.13, 0.82] | 0.61 [0.35, 0.80] |
| `equal` | 0.45 | 0.54 |
| `mqm_heavy` | 0.53 | 0.62 |
| `mqm_only` | 0.42 | 0.52 |
| `terminology_heavy` | 0.34 | 0.54 |
| `metric_heavy` | 0.54 | 0.55 |
| `no_judge` | 0.16 | 0.31 (−0.31 vs `default`, [−0.54, −0.06]) |

- `default` is the best or within 0.01 of it in every scope.
- The pooled `no_judge` loss is the only difference whose interval excludes 0. But the
  th→en half was graded by the judge's own model, which would favour the judge.

**Check: the scorer's stored `overall`** (computed per scoring unit, see the departure)
gives ρ 0.65 [0.19, 0.95] en→th, 0.61 th→en and 0.61 pooled. That is close to the
recomputed `default`, so the item-level recomputation does not change the reading.

**How to read it.**

- The en→th reviewer ratings come from one style point, Arabic digits in Thai, and from
  segment length (see the setup). They are a weak test of any weighting.
- With 15 segments every interval is about 0.9 wide.
- What the review does show:
  - no tried weighting is better than the default on these ratings;
  - the judge's layer carries most of the signal any weighting has.
- It does not show that the default is optimal.

The v0.3 references were reviewed by an LLM, not a native speaker, and the set is statute
text only.

## Reproduce

```bash
cp -r runs/20261128T030631Z <copy>
uv run parlance eval-score <copy> --no-critic          # L1, L2 by the current scorer; no model call
uv run parlance judge-calibration weights docs/results/2026-12-06-judge-calibration-oic-v0.3 \
  runs/20261128T030631Z --rescored <copy> --out docs/results/2026-12-19-weight-review-oic-v0.3
```

The run folders are git-ignored. `weights.json` holds the numbers. It has no text.
