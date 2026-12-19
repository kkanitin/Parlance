# Judge calibration: the L4 MQM judge against a bilingual reviewer (PAR-205)

How far can the L4 MQM judge be trusted, and how often would a reviewer ship Parlance's
translation with no edits?

> **Status: graded, not reported yet.** This folder holds the seeded sample and the
> rules the result will be read by. Both were committed before any reviewer grade
> existed, as PAR-204 did with its targets. Grading finished on 2026-12-19. One change to
> the rules was decided after grading but before `report` was run: see
> [Departure from the plan](#departure-from-the-plan). The result section is added when
> the graded sheet is imported.

## Setup

- **Outputs graded:** the tuning baseline run `20261128T030631Z`
  ([PAR-204](../2026-11-28-tuning-baseline-oic-v0.3/README.md)) on the
  `oic-insurance-acts@0.3` tuning set (sha256 `dd5caa26…`). The run's outputs are in the
  git-ignored run folder.
- **The judge being calibrated:**
  - the baseline's own L4 scores, as stored in its `scorecards.jsonl`;
  - Opus 5.5 with `critique.v2@675b0386`, run 3 times per item;
  - each item's MQM score and error counts per severity are the means over the 3 runs.

  These are the scores the tuning rounds relied on. The judge is not run again.
  PAR-224 and PAR-225 changed the L1 facts gate and the L2 labels, not L4, so these MQM
  scores still stand.
- **Sample:** `judge-calibration sample`, seed 20261206. 15 segments per direction:
  - 10 outputs of `full`, the variant whose "no edits needed" rate is measured;
  - 5 outputs of the other variants, to widen the range of quality the judge is
    compared on: 2 `google`, 2 `plain` and 1 `deepl` per direction, the split drawn by
    lot.

  No item appears twice. The sheet is shuffled within each direction.
- **Reviewer:** planned as one bilingual Thai/English reviewer who knows insurance.
  As graded:
  - **en→th (s01–s15):** the project's owner, recorded as `owner`.
  - **th→en (s16–s30):** Claude Opus 5.5 (`claude-opus-5-5`), recorded as
    `claude-opus-5-5 (LLM, delegated by the owner)`. The owner is not a native English
    speaker and delegated this direction. The model graded from the same sheet and
    `grading-guide.md`, without `sample.json`, the judge's scores or any other LLM review.
- **Blind sheet:** the reviewer sees the segment number, direction, document, the
  preceding provision (`context_before`), the source and the translation. The sheet
  doesn't show the variant, the reference (LLM-reviewed, PAR-21) or the judge's score.
  `sample.json` holds the variant and the judge's numbers per segment. **The reviewer
  reads only [`grading-guide.md`](grading-guide.md) before grading, not this README or
  `sample.json`.**
- **Limitation:** the reviewer is the project's author, not an independent reviewer.
  The sheet is not fully blind to the variant either. Some outputs give theirs away:
  Google writes Arabic digits where Parlance follows the Thai digits of the statute.
  The result is a self-review. It is never to be described as independent or
  native-verified.
- **Limitation, th→en:** these grades come from an LLM, and from the judge's own model
  (Opus 5.5). Agreement on th→en measures a model agreeing with itself, not the judge
  against a person. It is never to be described as a human or bilingual review.

## How the result will be read (fixed before grading)

Everything is measured per segment. Spans are not aligned.

- **MQM correlation:** Spearman's ρ between the judge's MQM and the reviewer's MQM.
  - Ties take their mean rank.
  - 95% percentile bootstrap interval over segments: 2,000 resamples, seeded with the
    sample seed.
  - The reviewer's MQM uses the judge's formula: 100 − (1 × minor + 5 × major + 25 ×
    critical) × 100 / target words, floored at 0. Target words are counted as the L4
    layer counts them, so both scores have the same denominator. This was checked on
    all 30 sampled segments: the stored error means reproduce the judge's MQM exactly.
- **Major and critical errors:** does the segment have one?
  - The judge says yes when its mean count of major plus critical errors is at least
    0.5: in at least 2 of its 3 runs, or close to it.
  - **Precision** is the share of the judge's flags the reviewer agrees with.
  - **Recall** is the share of the reviewer's flagged segments the judge also flags.
- **Severity agreement:** Cohen's κ on each segment's worst severity (none, minor, major
  or critical), unweighted and with quadratic weights (severity is ordinal).
  - The judge's worst severity is the highest severity whose mean count, counted with
    the severities above it, reaches 0.5. For example, one major in 1 of 3 runs is not
    major.
- **"No edits needed" rate:** the share of `full` segments the reviewer would ship as
  they are, per direction (n = 10), with a 95% Wilson interval.
  - The target is about 80%, with a stretch of 90% or more (PAR-198).
  - The rate over all 15 segments of each direction is reported apart. It mixes
    variants and is not a Parlance figure.
- **Directions:** each result is reported per direction (15 segments) and pooled (30).

**Verdict rule.** Applied to the pooled 30 segments:

| Verdict | When | What the tuning rounds do with L4 |
|---|---|---|
| Usable | ρ ≥ 0.6, its interval above 0, recall ≥ 0.7, quadratic κ ≥ 0.6 | Use L4 as a measure, with the PAR-204 noise rules |
| Advisory | anything between | Decide on L1 and L2; L4 differences only as a hint |
| Poor | ρ < 0.4, or recall < 0.5, or quadratic κ < 0.4 | Decide on L1 and L2; report L4 but never act on it |

Recall is judged only if the reviewer flags at least 4 segments. Below that, the result
says recall could not be measured, and the verdict rests on ρ and quadratic κ alone. It
can then be at most Advisory. Precision is reported but plays no part in the verdict,
because it rests on the judge's 3 flags (below).

**30 segments give wide intervals.** One segment moves a direction's no-edits rate by 10
points. At 8 of 10 accepted, the Wilson interval is 49% to 94%. A ρ of 0.6 on 30
segments has a 95% interval of roughly 0.3 to 0.8. Read this as a check that the
judge is not far off, not as a precise measurement.

**What is known before grading.** The judge's worst severities in this sample:

| Direction | none | minor | major | critical |
|---|---|---|---|---|
| en→th | 8 | 7 | 0 | 0 |
| th→en | 5 | 7 | 3 | 0 |

So precision rests on 3 judge flags, all th→en, and en→th has none. 11 of the 30
segments score MQM 100. Both limit what the result can show.

## Departure from the plan

Decided on 2026-12-19, after grading and before `report` was run, so before any
agreement figure was seen.

- **The verdict rule is applied to en→th only** (15 segments, graded by the owner), not
  to the pooled 30. The th→en grades come from the judge's own model, so pooling them
  would raise agreement for that reason alone.
- **th→en and the pooled 30 are still reported**, as supplementary rows labelled
  LLM-graded and mixed. Neither counts toward the verdict.
- **What follows for en→th:** the rule's other parts are unchanged. Recall is judged only
  if the reviewer flags at least 4 segments; below that, the verdict rests on ρ and
  quadratic κ and is at most Advisory. With 15 segments the intervals are wider than the
  30-segment figures above.

## Reproduce

```bash
uv run parlance judge-calibration sample runs/20261128T030631Z docs/results/2026-12-06-judge-calibration-oic-v0.3
# grade runs/20261128T030631Z/judge-calibration-sheet.csv, following grading-guide.md
uv run parlance judge-calibration import runs/20261128T030631Z/judge-calibration-sheet.csv \
  docs/results/2026-12-06-judge-calibration-oic-v0.3 --reviewer owner --date 2026-12-19 \
  --pair-reviewer "th->en=claude-opus-5-5 (LLM, delegated by the owner)"
uv run parlance judge-calibration report docs/results/2026-12-06-judge-calibration-oic-v0.3
```

The sampling needs the git-ignored run folder. Don't run `sample` again: it would replace
the sample and the sheet, so it refuses without `--force`. Once `sample.json` and
`annotations.jsonl` are committed, `report` needs neither the run nor the network.

## Files

- **`grading-guide.md`:** what the reviewer reads before grading.
- **`sample.json`:** the key to the sheet. Per segment: the segment number, item id,
  variant, direction, target word count and the judge's MQM and mean error counts. Also
  the run id, dataset sha256, critic, template, severity weights and seed. No text.
- **`annotations.jsonl`** (after grading): per segment, the reviewer's errors (category,
  severity, subtype), accept yes/no, the reviewer and the date. No text, no comments.
- **`report.json`** (after grading): the numbers above and the reviewer of each
  direction, as written by `report`.
