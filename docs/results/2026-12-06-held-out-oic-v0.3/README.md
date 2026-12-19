# Held-out validation at the tuning milestones (PAR-212)

PAR-212 (epic PAR-198) asks two questions:

- **Did tuning overfit the tuning set?** The 50-item held-out set (25 per direction) was
  not used in rounds 1–3 or in model selection. Here it is translated once per tuning
  milestone and compared, per direction and layer, with the same configuration's
  results on the tuning set.
- **Do other domains and languages have critical errors?** That spot check is a
  separate write-up, in [`../2026-12-06-spot-check/`](../2026-12-06-spot-check/README.md).

> The v0.3 references were reviewed by an LLM, not a native speaker (PAR-21, PAR-200),
> and the set is **statute text only** (Thai insurance acts). **The L4 numbers come from an
> LLM critic that has not been calibrated against a human reviewer** (Opus 5.5,
> `critique.v2@675b0386`). That calibration is PAR-205, still to do. With 25 items per
> direction, one held-out item is about 4 points.
>
> **Calibrated later (PAR-205, 2026-12-19): Advisory.** Read L4 differences as a hint only ([result](../2026-12-06-judge-calibration-oic-v0.3/README.md#result)).

## Result

**No sign of overfitting.** At neither milestone, in neither direction, is any layer
significantly worse on the held-out set than on the tuning set. A gap counts as
significant when its 95% interval excludes 0.

| Milestone | Pair | Overall: tuning → held-out | Gap [95% interval] | Worse beyond noise? |
|---|---|---|---|---|
| Round 1 | en→th | 95.1 → 90.8 | −4.3 [−13.4, +2.1] | no. The gap is one capped item, s129 (see below) |
| Round 1 | th→en | 95.8 → 95.6 | −0.2 [−1.7, +1.2] | no |
| Round 3 and model selection | en→th | 96.5 → 95.5 | −1.0 [−3.6, +1.3] | no |
| Round 3 and model selection | th→en | 96.1 → 96.7 | +0.5 [−0.4, +1.5] | no |

**The milestones.** Round 3's candidate and PAR-209's choice are the same configuration,
so one held-out run covers both milestones:

- **Round 1:** `full` on `translate.v1`, with English targets as en-GB, the configuration
  round 1 kept. The tuning side is the PAR-204 baseline and the PAR-206 re-run.
- **Round 3 and model selection:** Sonnet 5.5, `full` + `stable_prefix` on `translate.v3`,
  with `--target-locale en-US`. The tuning side is round 3's two runs and PAR-209's two
  Sonnet runs.

**These held-out runs were made today, after the fact.** The ticket asks for a held-out
run at each milestone. The round 1 milestone was not run at the time, so its
configuration was run now, on git `3b22be8`. Both held-out runs use the fixed scorer.

### Targets on the held-out set (final configuration)

These are the PAR-198 starting targets, for the final configuration:

| Target | en→th | Met | th→en | Met |
|---|---|---|---|---|
| L1 failed items: 0 | 0 | yes | 0 | yes |
| L2 adherence ≥ 95 (fixed scorer) | 96.8 | yes | 96.5 | yes |
| L2 consistency ≥ 95 | 81.8 | **no, as scored**: checker artefacts, see below | 90.9 | **no, as scored**: checker artefacts |
| Major ≤ 1.0 /500w | 0.45 | yes (stretch too) | 0.00 | yes (stretch too) |
| Minor ≤ 5 /500w | 3.16 | yes | 3.93 | yes |
| COMET ≥ best external (89.5, 85.6) | 92.8 | yes | 88.3 | yes |

**The final configuration has no critical error on the held-out set.** It has no L1
failure, and no MQM critical error in the mean of 3 critic calls.

## Held-out against tuning, per layer

The gap is held-out minus tuning. Each tuning item is averaged over its runs. The
interval is an unpaired bootstrap, because the two sets have different items.
`compare_held_out.py` computes it. `*` means the interval excludes 0.

**Round 1** (`full`, `translate.v1`, en-GB). Tuning: 2 runs, 50 items per direction.
Held-out: 1 run, 25 items per direction.

| Pair | Layer | Tuning | Held-out | Gap [95% interval] |
|---|---|---|---|---|
| en→th | L1 failed items (%) | 0.0 | 4.0 | +4.0 [+0.0, +12.0] |
| en→th | Overall | 95.1 | 90.8 | −4.3 [−13.4, +2.1] |
| en→th | MQM | 94.8 | 94.9 | +0.1 [−5.5, +4.7] |
| en→th | COMET | 92.1 | 92.6 | +0.5 [−0.8, +1.8] |
| en→th | Terminology (item) | 99.9 | 96.8 | −3.1 [−8.5, +0.2] |
| en→th | Major /500w | 1.79 | 0.75 | −1.03 [−2.94, +1.06] |
| en→th | Minor /500w | 3.51 | 3.61 | +0.10 [−3.23, +4.37] |
| th→en | L1 failed items (%) | 0.0 | 0.0 | +0.0 |
| th→en | Overall | 95.8 | 95.6 | −0.2 [−1.7, +1.2] |
| th→en | MQM | 97.2 | 97.1 | −0.2 [−2.5, +2.0] |
| th→en | COMET | 87.2 | 88.3 | +1.1 [−0.4, +2.5] |
| th→en | Terminology (item) | 99.5 | 96.5 | −3.0 [−8.3, +0.5] |
| th→en | Major /500w | 0.98 | 0.39 | −0.58 [−1.62, +0.51] |
| th→en | Minor /500w | 8.03 | 8.12 | +0.09 [−4.27, +5.43] |

**Round 3 and model selection** (Sonnet 5.5, `full` + `stable_prefix`, `translate.v3`,
en-US). Tuning: 4 runs, 50 items per direction. Held-out: 1 run, 25 items per direction.

| Pair | Layer | Tuning | Held-out | Gap [95% interval] |
|---|---|---|---|---|
| en→th | L1 failed items (%) | 0.0 | 0.0 | +0.0 |
| en→th | Overall | 96.5 | 95.5 | −1.0 [−3.6, +1.3] |
| en→th | MQM | 96.7 | 96.3 | −0.4 [−4.1, +2.8] |
| en→th | COMET | 92.6 | 92.8 | +0.3 [−1.0, +1.5] |
| en→th | Terminology (item) | 100.0 | 96.8 | −3.2 [−8.6, +0.0] |
| en→th | Major /500w | 1.72 | 0.45 | −1.27 [−3.17, +0.54] |
| en→th | Minor /500w | 2.37 | 3.16 | +0.79 [−1.90, +5.05] |
| th→en | L1 failed items (%) | 0.0 | 0.0 | +0.0 |
| th→en | Overall | 96.1 | 96.7 | +0.5 [−0.4, +1.5] |
| th→en | MQM | 98.4 | 99.1 | +0.7 [−0.5, +2.1] |
| th→en | COMET | 87.6 | 88.3 | +0.8 [−0.6, +2.2] |
| th→en | Terminology (item) | 98.9 | 96.5 | −2.4 [−7.7, +1.3] |
| th→en | Major /500w | 0.38 | 0.00 | −0.38 [−0.73, −0.09] * |
| th→en | Minor /500w | 3.26 | 3.93 | +0.67 [−1.52, +3.05] |

How to read it:

- **Lower major-error rates on the held-out set come from the item mix, not from better
  translations.** The tuning set holds the long items where the en→th rate is driven by
  the PAR-226 artefact, such as s66.3. The one `*` gap, th→en major errors, goes in the
  held-out set's favour, so it says nothing about overfitting.
- **The terminology gap is borderline, and it is all checker artefacts.**
  - The item-level terminology score is 0.7 × adherence + 0.3 × consistency.
  - Every tuning item scores 100 en→th, so the interval reaches 0 only at its edge.
  - Every miss behind the gap was read by hand, and none is a model error. They are
    listed below, and each appears identically in both held-out runs. Each is a nested
    term, a label in another sense, or a plural.
- **Consistency gets no gap.** It is computed per document over different sets of terms.
  The held-out set has only 11 repeated terms en→th, so two terms are 18 points.

## What the held-out misses are

The outputs were read to find the cause of each miss. No configuration was changed
because of them. Later tuning, PAR-213 included, must not use them.

**L2 misses on the labels.** The eval's term accuracy on the held-out set is 89% en→th
and 97% th→en for both configurations. The fixed scorer gives 96.8 and 96.5.

- **Nested terms:**
  - "paragraph" is labelled where the source says "paragraph one". The output's วรรคหนึ่ง
    is glossary v2's "first paragraph" (s44, s75, s102 en→th).
  - "license", "life insurance agent" and "life insurance broker" sit inside
    "ใบอนุญาตเป็นตัวแทนประกันชีวิต" (s129 en→th).
- **Labels in another sense:**
  - "insured" in "the insured amount" (s27.6-i01 en→th). The reference doesn't use
    ผู้เอาประกันภัย either.
  - ปี inside รายงานประจำปี, "annual report" (s44 th→en).
- **A plural:** "one year" against the glossary's "years" (s92 th→en), as in round 2.
- **A paraphrase of a label:** "the qualifications set out in the following" against
  "following qualifications" (s87.1-intro th→en). The reference uses neither.

**Consistency.** The held-out runs score 81.8 en→th (9 of 11 terms rendered one way) and
90.9 th→en (20 of 22).

- **en→th:** "insured" in "insured amount", and "office" meaning a post ("political
  office", "removed from his office").
- **th→en:** คณะกรรมการ inside the names of other bodies. These are
  คณะกรรมการควบคุมบริษัท, "Control Committee" (s58, s61), and คณะกรรมการบริหารกองทุน,
  "Fund Management Committee" (s86.4), as in s87 on the tuning set. ปี is also counted
  in "annual report" and "one year".

**The round 1 L1 failure is real** (s129 en→th, round 1 configuration only). The year
"2510" was written with U+0E60, an unassigned code point, in place of the Thai digit
zero (U+0E50), so it reads "251?". This is the same failure as round 3's s122 in `full`.
The final configuration doesn't have it on this item. One run is not enough to show that
`translate.v3` fixes it.

## Setup

- **Held-out set:** `oic-insurance-acts@0.3` `test_set.held_out.jsonl` (sha256
  `7ad96ace…`), 50 items, 25 per direction. It is drawn from the full set minus M and
  shares no item or text with the tuning set (`split.json`, seed 20261127).
- **Context:** glossary v2 (`7cbd9167…`) and the v0.3 translation memory, as in tuning.
- **Translator:** Sonnet 5.5 at temperature 0, with concurrency 8. There were no errors,
  numbering failures or extra-text flags in either run.
- **Scoring:** `eval-score` on the fixed scorer (PAR-224 and PAR-225 merged, git
  `3b22be8`):
  - L1 gates.
  - L2 against glossary v2.
  - L3 COMET `Unbabel/wmt22-comet-da`.
  - L4 from the Opus 5.5 critic, 3 calls per item.
  - Weights 0.5 / 0.3 / 0.2.
- **The tuning side on the same scorer.** The tuning runs were scored before the fix.
  - Copies of their run folders were re-scored with `eval-score --no-critic` (no model
    call): L1, L2 and COMET.
  - Their committed MQM scores were reused. The fix doesn't touch the critic.
  - Each item's overall was shifted by its change in L2 and L1, as described in
    `compare_held_out.py`. Tested on the stored scorecards, the linear form behind the
    shift is within 0.0–0.3 points of the scorer's overall per direction, and the shift
    cancels most of that difference.
- **Scorer fixed again after the PR #45 review (scoring method version 3).** The committed
  scorecards above are version 2. Copies of both run folders were re-scored on version 3
  with `eval-score --no-critic` (no model call):
  - No L1 result and no document L2 adherence changes. Adherence is still 96.8 en→th and
    96.5 th→en.
  - One unit score changes. The label "following qualifications" (มีคุณสมบัติ ดังต่อไปนี้)
    spans the space at which Thai sentences are split. Version 2 found it in no segment,
    so the paraphrase miss in s87.1-intro th→en lowered L2 but not overall. Version 3
    finds it, and that item's overall drops 30 points.
  - th→en overall would be about 1.2 points lower (30 ÷ 25 items) in both runs. Round 1
    and the final configuration move together, so the comparison between them stands.
    The held-out-against-tuning deltas were computed on version 2 and are not recomputed.
- **Recorded:** both runs in Postgres (`experiments record`).
- **Spend:** about $2.10.
  - Translation: $0.17 per run.
  - Critic: $1.01 for round 1 and $0.87 for the final configuration.

Reproduce. This needs the local, git-ignored `runs/` folders of the tuning runs:

```bash
S=data/public/v0.3
uv run --extra comet parlance eval --set $S/test_set.held_out.jsonl --modes full \
  --glossary-csv $S/glossary.csv --memory-file $S/translation_memory.csv --concurrency 8
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run --extra comet parlance eval \
  --set $S/test_set.held_out.jsonl \
  --features domain,glossary,register,context,memory,stable_prefix \
  --glossary-csv $S/glossary.csv --memory-file $S/translation_memory.csv \
  --target-locale en-US --concurrency 8
uv run --extra comet parlance eval-score runs/<id> --judge-repeats 3 --concurrency 6
# each tuning run: re-score a copy on the fixed scorer, no model call
cp -r runs/<tuning id> scratch/<tuning id>
uv run --extra comet parlance eval-score scratch/<tuning id> --no-critic
V="llm[domain+glossary+register+context+memory+stable_prefix]"
python docs/results/2026-12-06-held-out-oic-v0.3/compare_held_out.py held-out-vs-tuning.json \
  --name "round 1" \
  --tuning "runs/20261128T030631Z::scratch/20261128T030631Z::full" \
  --tuning "runs/20261206T030225Z::scratch/20261206T030225Z::full" \
  --held-out "runs/<round 1 held-out id>::full" \
  --milestone --name "round 3 and model selection" \
  --tuning "runs/20261206T034335Z::scratch/20261206T034335Z::$V" \
  --tuning "runs/20261206T035630Z::scratch/20261206T035630Z::$V" \
  --tuning "runs/20261206T055709Z::scratch/20261206T055709Z::$V" \
  --tuning "runs/20261206T060613Z::scratch/20261206T060613Z::$V" \
  --held-out "runs/<final held-out id>::$V"
```

## Files

- **`run-round-1/`** (`20261206T072150Z`) and **`run-final/`** (`20261206T072210Z`):
  `manifest.json`, `summary.md`, `comparisons.json`, `scorecard.json` and
  `scorecards.jsonl`. The scorecards hold scores only, no text.
- **`held-out-vs-tuning.json`:** the comparison per milestone, direction and layer, with
  run ids, the seed (20261206) and 10,000 resamples.
- **`compare_held_out.py`:** the script that writes it.
- **Not committed:** the outputs, in the git-ignored run folders, and the re-scored copies
  of the tuning runs.
