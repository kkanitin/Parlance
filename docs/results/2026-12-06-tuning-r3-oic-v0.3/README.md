# Tuning round 3: MQM major errors, then fluency and style, on the v0.3 tuning set (PAR-208)

Round 3 of quality tuning (PAR-198) targets L4. The aim is MQM major errors ≤ 1.0 per
500 English-side words (stretch ≤ 0.5), then fewer minor errors (≤ 5) and better fluency
and style, per direction, without losing rounds 1 and 2 (L1 = 0, L2 ≥ 95%).

> The v0.3 references were reviewed by an LLM, not a native speaker (PAR-21, PAR-200),
> and the set is **statute text only** (Thai insurance acts). **The L4 numbers come from an
> LLM critic that has not been calibrated against a human reviewer** (Opus 5.5,
> `critique.v2@675b0386`). That calibration is PAR-205, still to do, and needs a bilingual
> reviewer. With 50 items per direction, one item is about 2 points.
>
> **Calibrated later (PAR-205, 2026-12-19): Advisory.** Read L4 differences as a hint only ([result](../2026-12-06-judge-calibration-oic-v0.3/README.md#result)).

## Result

| Target (per direction) | th→en | en→th |
|---|---|---|
| Major ≤ 1.0 /500w (stretch ≤ 0.5) | **met** by `full+stable_prefix` on `translate.v3`: 0.17 and 0.22, under the stretch | **not met as scored**: 1.23–2.40 in every variant. Most is a scorer artefact (PAR-226); without it, about 0.2–0.8 |
| Minor ≤ 5 /500w | met by every variant, `full` included: the **locale fix**, not tuning, did this | met by every variant |
| L1 = 0 | v3 `stable_prefix`: 0 and 0 | v3 `stable_prefix`: 0 and 0 |
| L2 ≥ 95 on the labels | 98% and 99% | 98% and 98% |
| Stop criteria | – | **not reached**: real critical errors remain (see below) |

**The ticket closes with the en→th gap stated, not closed.** The remaining en→th major
errors are mostly the scorer splitting the Thai output at the wrong boundaries (PAR-226).
No prompt change can fix that. The real critical errors are listed below.

**Candidate for PAR-209:** `full` + `stable_prefix` on `translate.v3`, with
`--target-locale en-US` for this corpus. The default template stays `translate.v2`
(and `full` stays on `translate.v1`). Changing the default is a decision for PAR-209.

## What changed in this round

1. **Measurement: `eval --target-locale en-US`** (commit `27d0f28`). The tuning set
   sets no locale, so English targets defaulted to en-GB. The v0.3 references (25 uses)
   and glossary v2 spell "license" the US way, as the regulator's English does. In the
   PAR-206 re-run, the critic marked 18 of the 45 th→en minor errors as British-English
   locale errors on "license". The override applies only to targets. When the English
   **source** of en→th was given as en-US, Sonnet wrote Arabic digits in the Thai, so
   sources are left alone.
2. **Prompt: `translate.v3`** (commit `72643b9`, `translate.v3@8e3ebf8f`). It is
   `translate.v2` plus four rules aimed at what the critic flagged:
   - no notes (a th→en output once added a note about the glossary's capitalisation);
   - no full stop on a segment that is only part of a sentence (the Thai segmenter splits
     at the space before และ, giving "in force. and other reserves");
   - natural target word order (translationese was the largest fluency group);
   - a glossary entry fixes the words, not their capitalisation (glossary v2 has
     "commission" in lower case for the Commission).

   `PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3` uses it in place of v2. The default is still v2.
3. **Reported, not changed:** PAR-226, the moved-clause artefact in L4.

### Because of the locale change, earlier th→en numbers aren't comparable

The PAR-204 baseline and the PAR-206 re-run scored th→en as en-GB. Their minor-error rates
(7.53 for `full` in the re-run) count "license" as an error and **can't be compared** with
this round's. With en-US and no prompt change, `full` scores 4.41 and 3.96. PAR-209
and the held-out run (PAR-212) need `--target-locale en-US` too, or they will be scored on
a different basis.

## Runs

Two runs, each with three variants on the same 100 items, all with en-US targets:

- **`full`**: `translate.v1`. The control.
- **`full+stable_prefix`**: `translate.v3`. This is v1 against v3: the v2 order plus the
  four rules. PAR-177 compared v2 with v1 on chrF only, not on MQM.
- **`full+summary`**: `translate.v3` plus the PAR-177 document summary.

**`document` mode (summary + window), the PAR-177 go, could not run here.** `window`
needs neighbouring segments, and the tuning set is a sample that drops them. Running the
full test set would touch the held-out items. So `window` is untested on the tuning set.
The summaries were built from the 50 tuning items per direction, not the whole act.

| Run | Pair | Variant | L1 | Adherence (scorer) | Consistency | COMET | MQM | Major /500w | Minor /500w | Overall |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 `20261206T034335Z` | en→th | `full` (v1) | 0 | 94.7 | 96.0 | 92.4 | 95.0 | 1.23 | 3.64 | 93.9 |
| 1 | en→th | `+stable_prefix` (v3) | 0 | 92.7 | 96.0 | 92.6 | 95.3 | 1.43 | 3.18 | 93.7 |
| 1 | en→th | `+summary` (v3) | 0 | 92.7 | 96.0 | 93.2 | 98.6 | 1.36 | 1.30 | 95.8 |
| 1 | th→en | `full` (v1) | 1 (PAR-224 false positive) | 95.3 | 97.1 | 86.9 | 97.8 | 0.73 | 4.41 | 93.0 |
| 1 | th→en | `+stable_prefix` (v3) | 0 | 94.4 | 94.3 | 87.3 | 96.8 | **0.17** | 3.52 | 94.0 |
| 1 | th→en | `+summary` (v3) | 2 (1 real) | 93.9 | 88.6 | 87.1 | 98.1 | 0.56 | 3.01 | 91.8 |
| 2 `20261206T035630Z` | en→th | `full` (v1) | 1 (real) | 92.7 | 96.0 | 92.4 | 94.1 | 2.27 | 3.44 | 90.9 |
| 2 | en→th | `+stable_prefix` (v3) | 0 | 93.1 | 96.0 | 92.7 | 97.5 | 1.36 | 1.62 | 95.2 |
| 2 | en→th | `+summary` (v3) | 0 | 92.7 | 96.0 | 92.9 | 95.9 | 2.40 | 2.21 | 94.0 |
| 2 | th→en | `full` (v1) | 0 | 95.7 | 100.0 | 87.2 | 97.4 | 1.17 | 3.96 | 94.9 |
| 2 | th→en | `+stable_prefix` (v3) | 0 | 94.6 | 94.3 | 87.6 | 99.0 | **0.22** | 2.96 | 95.5 |
| 2 | th→en | `+summary` (v3) | 0 | 93.6 | 88.6 | 87.8 | 99.2 | 0.56 | 2.46 | 95.2 |

On the labels (the eval's Term acc.), adherence is 97–99% for every variant in both runs.
The scorer's adherence is lower because of PAR-225. The `stable_prefix` th→en consistency
of 94.3 is one term: in s87, v3 writes "Fund Management Committee", which is the
reference's wording, and the checker doesn't count that as a rendering of the glossary's
"commission".

**How much the judge varies.** The mean per-item standard deviation of MQM across the 3
critic calls is 0.16–2.04 (en→th) and 0.28–0.73 (th→en).

## v3 against v1, paired

Δ is `+stable_prefix` (v3) minus `full` (v1) in the same run, with a 95% paired bootstrap
interval. `*` marks p < 0.05.

| Pair | Metric | Run 1 | Run 2 |
|---|---|---|---|
| en→th | MQM | +0.3 [−3.4, +3.8] | +3.3 [+0.7, +6.6] * |
| en→th | Major /500w | +0.19 [−1.19, +1.71] | −0.91 [−2.34, +0.12] |
| en→th | Minor /500w | −0.45 [−3.11, +1.95] | −1.82 [−3.70, −0.48] * |
| en→th | Overall | −0.3 [−2.6, +2.3] | +4.3 [+0.9, +9.4] * |
| th→en | Major /500w | −0.56 [−1.31, +0.00] (p 0.117) | −0.95 [−2.10, −0.22] (p 0.063) |
| th→en | Minor /500w | −0.89 [−2.20, +0.38] | −1.00 [−2.41, +0.29] |
| th→en | COMET | +0.4 [−0.5, +1.1] | +0.5 [+0.0, +0.9] |
| th→en | Overall | +1.0 [−2.7, +5.8] | +0.6 [−0.1, +1.3] |

- **th→en major errors fall in both runs, but the drop is not significant in either.** It
  goes the same way twice, which is not the same as a significant gain.
- **Don't read run 2's en→th overall +4.3 as a v3 gain.** A good part of it comes from
  the control: `full` corrupted a section number in s122 (an L1 failure, so its overall
  is capped).
- **`full+summary` is ruled out.** It cuts minor errors significantly in both directions
  (th→en −1.39 and −1.51, both p < 0.03). But in run 1 one output lost its segment
  numbering, and s115-i03 came back cut short: half the item missing, an L1 omission
  and an MQM critical error. That item also drives its lower consistency (88.6): the
  terms are missing, not rendered differently.

Comparison files: `compare-run-<n>-full-vs-v3-<variant>.json`.

## Which v3 rules did anything

Counted on the th→en outputs, runs 1 and 2:

| What was counted | `full` (v1) | `+stable_prefix` (v3) |
|---|---|---|
| ". and" break mid-sentence | 1, 3 | **0, 0** |
| "Commission" : "commission" | 9 : 22, 9 : 22 | 17 : 11, 17 : 10 |
| Full stop missing at a real sentence end | 0, 0 | 1, 1 (s115-i03, "…Procedure Code In respect of…") |
| A "Note:" in the output | 0, 0 | 0, 0 |

- **The partial-segment rule works.** Its cost is one missing full stop at a real
  sentence end per run. The Thai source has no sentence punctuation for the model to go by.
- **The capitalisation rule helps only partly.** With en-US targets, v1 writes
  "commission" in lower case more often than it did under en-GB (23 : 10 in the
  PAR-204 baseline).
- **The no-notes rule is untested.** The note appeared once, in the PAR-206 re-run, and
  no variant wrote one here.
- **The word-order rule wasn't counted separately.** The fall in minor errors is its only
  trace.

## en→th major errors: mostly the scorer (PAR-226)

The raw rates are the 3-repeat means in the table above, 1.23–2.40. They miss the target
in every variant.

**What the evidence shows.** The scorer aligns the source and output sentence by sentence
and sends each unit to the critic on its own. On the Thai side, a boundary can land in
the wrong place. A clause that is in the output then sits in the neighbouring unit, and
the critic reports it twice: an omission in one unit, and an addition ("text belonging to
the previous segment") in the next. **The v0.3 reference itself, scored as if it were an
output, gets the same errors**: 4 majors on s66.3 and 2 on s71. Filed as **PAR-226** under
the scoring epic; the scorer is not changed here.

**An estimate without it.** One critic pass over the items with a major or critical
error, split by a rule: each "adds text from the previous/next segment" error and one
omission in the same item count as one moved clause. This is a single pass, not 3, and
conservative: s66.3's leftover omission is the artefact too.

| Run | Variant | Serious errors (1 pass) | Moved-clause artefacts | Other | Other /500w |
|---|---|---|---|---|---|
| 1 | `full` | 7 | 6 | 1 | 0.19 |
| 1 | `+stable_prefix` | 10 | 6 | 4 | 0.78 |
| 1 | `+summary` | 7 | 6 | 1 | 0.19 |
| 2 | `full` | 11 | 8 | 3 | 0.58 |
| 2 | `+stable_prefix` | 7 | 6 | 1 | 0.19 |
| 2 | `+summary` | 10 | 8 | 2 | 0.39 |

Without the artefact, every variant is at or under 1.0. Once PAR-226 is fixed, re-score
these runs. Only the critic needs calling again, about $7 per run.

## Real critical errors, and what the gates miss

L1 here means that no gate fired. **It is not the same as "no critical error".** The gates
missed the first two below, which the critic marked critical in all 3 of its calls:

| Run | Variant | Item | Error |
|---|---|---|---|
| 1 | `+stable_prefix` (v3) | `life-act-s125-en-th` | "officer" dropped from the list of exempt persons |
| 1 | `+stable_prefix` (v3) | `life-act-s86.2-i06-th-en` | an exception clause added that is not in the source ("other than for an offense committed through negligence or a petty offense") |
| 1 | `+summary` (v3) | `life-act-s115-i03-th-en` | output cut short after a numbering failure (the omission gate fired) |
| 2 | `full` (v1) | `life-act-s122-en-th` | the section number written with a character that is not a Thai digit (the facts and identifiers gates fired) |

Neither v3 critical error recurs in run 2, where v3 has none. **The "0 critical errors"
stop criterion is not reached**, so prompt tuning is not finished by the ticket's own
rule. One template change was tried. Whether further changes move scores less than
noise was not tested.

The L1 gate false positive on `life-act-s124-th-en` ("14 April 2510 B.E.") is PAR-224,
as in round 1.

## Setup

- **Test set:** `oic-insurance-acts@0.3` tuning set (`test_set.tuning.jsonl`, sha256
  `dd5caa26…`), 100 items, 50 per direction. The held-out set was **not** run.
- **Context:** glossary v2 (`data/public/v0.3/glossary.csv`, sha256 `7cbd9167…`) and the
  v0.3 translation memory, the same as PAR-204 and PAR-206.
- **Translator:** Sonnet 5.5 at temperature 0, on git `72643b9`, with concurrency 8 and
  `PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`. There were no errors and no rate-limit retries.
- **Scoring:** `eval-score`, as in PAR-206:
  - L1 gates.
  - L2 against glossary v2.
  - L3 COMET `Unbabel/wmt22-comet-da`.
  - L4 from the Opus 5.5 critic, run 3 times per item.
  - Weights 0.5 / 0.3 / 0.2.
- **Recorded:** both runs in Postgres (`experiments record`).
- **Spend:** about $16 in total.
  - Each run: $1.19 or $1.16 for translation, plus about $6.2 for the critic.
  - About $1 of single-pass critic calls for the span checks.

Reproduce:

```bash
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run --extra comet parlance eval \
  --set data/public/v0.3/test_set.tuning.jsonl --modes full \
  --features domain,glossary,register,context,memory,stable_prefix \
  --features domain,glossary,register,context,memory,summary \
  --glossary-csv data/public/v0.3/glossary.csv \
  --memory-file data/public/v0.3/translation_memory.csv \
  --target-locale en-US --concurrency 8
uv run --extra comet parlance eval-score runs/<id> --judge-repeats 3 --concurrency 6
uv run parlance eval-compare runs/<id> runs/<id> --variant-a full \
  --variant-b "llm[domain+glossary+register+context+memory+stable_prefix]"
uv run parlance experiments record runs/<id>
```

## Files

- **Each run:** `run-1/` and `run-2/`, with `manifest.json`, `summary.md`,
  `comparisons.json`, `scorecard.json` and `scorecards.jsonl`. The scorecards hold
  scores only, no text.
- **The paired comparisons:** `compare-run-<n>-full-vs-v3-<variant>.json`.
- **Not committed:** the outputs, in the git-ignored run folders
  `runs/20261206T034335Z` and `runs/20261206T035630Z`, and the single-pass critic
  annotations behind the artefact estimate.
