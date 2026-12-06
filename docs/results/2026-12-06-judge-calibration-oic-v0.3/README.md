# Judge calibration: the L4 MQM judge against a bilingual reviewer (PAR-205)

How far can the L4 MQM judge be trusted, and how often would a reviewer ship Parlance's
translation with no edits?

> **Status: sample drawn, not graded yet.** This folder holds the seeded sample and the
> rules the result will be read by. Both were committed before any reviewer grade
> existed, as PAR-204 did with its targets. The result section is added when the
> graded sheet is imported.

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
- **Reviewer:** one bilingual Thai/English reviewer who knows insurance. The name and
  date are recorded at import.
- **Blind sheet:** the reviewer sees the segment number, direction, document, the
  preceding provision (`context_before`), the source and the translation. The sheet
  doesn't show the variant, the reference (LLM-reviewed, PAR-21) or the judge's score.
  `sample.json` holds the variant and the judge's numbers per segment. **Grade the sheet
  before opening `sample.json`.**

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
says recall could not be measured.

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

## Grading guide

The sheet is `runs/20261128T030631Z/judge-calibration-sheet.csv` (UTF-8, git-ignored).
For each row, fill in two columns:

- **`errors`:** every error in the **translation**, separated by `;`. Write each as
  `category/severity`, or `category/severity/translationese`. Write `none` if there
  is none. Example: `accuracy/major; fluency/minor/translationese`.
- **`accept`:** `yes` if you would ship the translation as it is, with no edits; `no`
  if it needs any edit.

`comment` is for your notes. It is not committed.

The categories and severities are the judge's own (`critique.v2`), so a disagreement
means a different judgement, not a different rubric:

| Category | Covers |
|---|---|
| `accuracy` | meaning changed, added or left out; wrong number, date, amount, name or negation |
| `terminology` | a term translated inconsistently or not as the approved glossary says |
| `fluency` | grammar, spelling, punctuation or wording that is wrong in the target language |
| `style` | wrong register or unnatural wording for the document type, meaning intact |
| `locale` | a target-locale convention not followed: number, date, time, currency or address format, punctuation and spacing, or text left in the source language |

`translationese` is a subtype of fluency or style only. It covers wording that follows
the source language instead of reading as if written in the target:

- copied clause structure or word order;
- nominalisations or passives kept where the target would change them;
- pronouns or references the target would leave out;
- connectors or idioms translated word for word;
- literal headers;
- register that doesn't fit the genre.

It is minor unless it makes the text hard to understand.

| Severity | Meaning |
|---|---|
| `critical` | a reader would act wrongly, or the legal or financial meaning changes |
| `major` | the meaning is unclear or partly wrong; a reviewer must fix it |
| `minor` | a small flaw that does not change the meaning |

Give one entry per error. Report errors, not preferences. Judge each row with its
`context_before`.

In Excel, save as **CSV UTF-8**. Google Sheets' CSV download is fine as it is.

## Reproduce

```bash
uv run parlance judge-calibration sample runs/20261128T030631Z docs/results/2026-12-06-judge-calibration-oic-v0.3
# grade runs/20261128T030631Z/judge-calibration-sheet.csv
uv run parlance judge-calibration import runs/20261128T030631Z/judge-calibration-sheet.csv \
  docs/results/2026-12-06-judge-calibration-oic-v0.3 --reviewer "<name>" --date <YYYY-MM-DD>
uv run parlance judge-calibration report docs/results/2026-12-06-judge-calibration-oic-v0.3
```

The sampling needs the git-ignored run folder. Once `sample.json` and
`annotations.jsonl` are committed, `report` needs neither the run nor the network.

## Files

- **`sample.json`:** the key to the sheet. Per segment: the segment number, item id,
  variant, direction, target word count and the judge's MQM and mean error counts. Also
  the run id, dataset sha256, critic, template, severity weights and seed. No text.
- **`annotations.jsonl`** (after grading): per segment, the reviewer's errors (category,
  severity, subtype), accept yes/no, the reviewer and the date. No text, no comments.
- **`report.json`** (after grading): the numbers above, as written by `report`.
