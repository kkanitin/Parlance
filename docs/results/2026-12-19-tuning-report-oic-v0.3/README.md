# Translation quality tuning: what it achieved and where it holds (PAR-213)

PAR-213 closes epic PAR-198. It compares the tuned configuration with the external and
plain-LLM baselines, per direction, on one scorer. It checks every PAR-198 target, gives
the held-out result next to the tuning-set result, and states where the result is valid.
No new translation or critic run was made, and nothing was spent.

> **Scope.** Validated on Thai↔English insurance law only: the `oic-insurance-acts` v0.3
> tuning and held-out sets, statute text. The references were **reviewed by an LLM, not a
> native speaker** (PAR-21, PAR-42); v0.3 adds glossary v2 and labels set by rule
> (PAR-200). Other domains and languages were **spot-checked for critical errors only**
> (PAR-212), with no quality claim, and are never averaged with these results.
>
> **L4 (MQM) is Advisory.** The judge (Opus 5.5, `critique.v2`, 3 runs averaged) was
> calibrated against the owner's grades on 15 en→th segments: Spearman 0.65, quadratic
> κ 0.47 ([PAR-205](../2026-12-06-judge-calibration-oic-v0.3/README.md)). That is a
> self-review. th→en was graded by the judge's own model, so it is no check of the judge.
> Every MQM number below is a hint, not a measurement to act on alone.

## The configurations

- **Baselines** (PAR-204 run `20261128T030631Z`, tuning set, 2026-11-28):
  - `google` and `deepl`, the external MT systems;
  - `plain`: Sonnet 5.5 with no context;
  - baseline `full`: Sonnet 5.5, glossary v2 and translation memory, `translate.v1`,
    English targets as en-GB.
- **Tuned:** Sonnet 5.5, `full` + `stable_prefix` with the `translate.v3` document
  template (`PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`), English targets as en-US
  (`--target-locale en-US`). It was chosen in round 3 (PAR-208) and model selection
  (PAR-209).
  - Tuning set, 4 runs, the same as PAR-212's tuning side:
    - round 3's `+stable_prefix` variant, runs `20261206T034335Z` and
      `20261206T035630Z`;
    - PAR-209's 2 Sonnet runs, `20261206T055709Z` and `20261206T060613Z`.
  - Held-out set: PAR-212's run `20261206T072210Z`.
- **The tuned configuration is opt-in, not the default.** The `full` mode still runs
  `translate.v1`, and the document template defaults to `v2`. Making it the default would
  move every existing `full` baseline and the regression gate's accepted run, so it is a
  separate decision.

## One scorer for every number

The runs were scored at different times, on scoring method versions 1 and 2. For this
report, copies of all six run folders were re-scored on **version 3** (the current
scorer) with `eval-score --no-critic`, which makes no model call.
[`report_tables.py`](report_tables.py) then puts the layers together as PAR-212's
`compare_held_out.py` does:

- L1 gates, L2 and COMET come from the version 3 re-score.
- MQM comes from the committed scorecards. PAR-224 and PAR-225 did not touch the critic.
- Overall is the committed overall, shifted by each item's change in layers. That is an
  approximation:
  - The scorer's overall is a mean over scoring units.
  - A change inside one unit that leaves the item's layers as they were is missed.
  - PAR-212 found one such case: version 3 lowers the held-out th→en overall by about
    1.2. It is not included below.

The figures are in [`tables.json`](tables.json). Where they differ from the earlier
write-ups, the difference is the scorer version. For example, baseline `full` en→th
adherence was 92.7 on version 1 and is 100.0 here.

**th→en MQM does not compare cleanly between baselines and tuned.** The baselines were
judged with en-GB targets, and the critic counted every US "license" as a locale error.
That was 18 of the 45 th→en minor errors in one baseline-configuration run (PAR-208). The
tuned runs were judged with en-US. The th→en MQM and minor-error gains over the baselines
are partly this fix.

## Baselines against tuned Parlance, tuning set

50 items per direction. The tuned figures are runs 1 / 2 / 3 / 4: round 3's two runs,
then PAR-209's two. "Critical" counts items whose mean MQM critical errors over the judge
runs is at least 0.5.

**en→th**

| System | L1 failed | Adherence | Consistency | COMET | Major /500w | Minor /500w | Critical | Overall |
|---|---|---|---|---|---|---|---|---|
| `google` | 3 | 85.9 | 48.0 | 89.0 | 7.34 | 12.22 | 4 | 79.9 |
| `deepl` | 0 | 81.4 | 48.0 | 89.5 | 8.51 | 17.61 | 4 | 83.4 |
| `plain` (Sonnet, no context) | 0 | 95.1 | 80.0 | 92.0 | 3.05 | 4.55 | 1 | 91.5 |
| baseline `full` | 0 | 100.0 | 96.0 | 92.5 | 1.75 | 3.51 | 0 | 95.3 |
| **tuned** | **0 / 0 / 0 / 0** | **100.0 (all 4)** | **96.0 (all 4)** | **92.6 / 92.7 / 92.4 / 92.5** | **1.43 / 1.36 / 1.36 / 2.73** | **3.18 / 1.62 / 2.34 / 2.34** | **1 / 0 / 0 / 0** | **95.6 / 97.1 / 96.9 / 96.4** |

**th→en**

| System | L1 failed | Adherence | Consistency | COMET | Major /500w | Minor /500w | Critical | Overall |
|---|---|---|---|---|---|---|---|---|
| `google` | 1 | 83.0 | 60.0 | 85.6 | 4.46 | 15.01 | 3 | 85.6 |
| `deepl` | 1 | 77.5 | 48.6 | 85.5 | 4.52 | 14.84 | 4 | 82.5 |
| `plain` (Sonnet, no context) | 0 | 82.5 | 60.0 | 87.0 | 1.06 | 3.35 | 2 | 90.8 |
| baseline `full` | 0 | 99.5 | 100.0 | 87.4 | 0.78 | 8.54 | 0 | 95.9 |
| **tuned** | **0 / 0 / 0 / 0** | **98.8 / 99.0 / 99.0 / 98.8** | **94.3 (all 4)** | **87.3 / 87.6 / 87.7 / 87.7** | **0.17 / 0.22 / 0.28 / 0.84** | **3.52 / 2.96 / 3.40 / 3.18** | **1 / 0 / 0 / 0** | **95.2 / 96.6 / 96.5 / 96.2** |

**Paired differences, tuned minus each baseline.** These are per item, with the tuned
runs averaged per item. The interval is a 95% bootstrap over the 50 items; `*` means it
excludes 0.

| Pair | Against | Overall | MQM | COMET |
|---|---|---|---|---|
| en→th | `google` | +16.7 [+9.9, +24.3] * | +14.0 [+7.8, +21.2] * | +3.6 [+2.4, +4.9] * |
| en→th | `deepl` | +13.1 [+9.8, +16.5] * | +13.6 [+9.4, +17.9] * | +3.0 [+2.1, +4.0] * |
| en→th | `plain` | +5.0 [+1.9, +8.9] * | +5.6 [+1.6, +10.5] * | +0.5 [−0.3, +1.3] |
| en→th | baseline `full` | +1.2 [−0.2, +3.1] | +1.6 [−0.4, +4.2] | +0.1 [−0.4, +0.6] |
| th→en | `google` | +10.5 [+6.5, +15.4] * | +8.6 [+4.6, +13.5] * | +2.0 [+1.4, +2.6] * |
| th→en | `deepl` | +13.6 [+8.8, +19.3] * | +10.4 [+6.0, +15.9] * | +2.1 [+1.0, +3.3] * |
| th→en | `plain` | +5.4 [+3.1, +8.0] * | +1.4 [−0.4, +3.3] | +0.6 [+0.1, +1.1] * |
| th→en | baseline `full` | +0.2 [−0.6, +1.0] | +0.9 [−0.6, +2.3] | +0.2 [−0.2, +0.6] |

How to read it:

- **Tuned Parlance is clearly better than every external and plain-LLM baseline** on
  overall, in both directions: +5 to +17 points, every interval above 0. Most of that
  comes from context, which baseline `full` already had.
  - Terminology: adherence of 99 to 100 against 78 to 95.
  - Consistency: 94 to 96 against 48 to 80.
  - MQM.
- **Tuning added little on top of baseline `full`.** Overall is up 1.2 en→th and 0.2
  th→en, and MQM is up 1.6 and 0.9. All four are inside noise. What tuning bought:
  - th→en minor errors fell from 8.54 to about 3.3 per 500 words, mostly from the locale
    fix;
  - en→th minor errors fell from 3.51 to 1.62–3.18;
  - th→en major errors are 0.17–0.84 against 0.78, which is no clear change. Round 3's
    drop with `translate.v3` was not significant either.
- **Critical errors are rare, not gone.** No tuned run fails an L1 gate. Round 3's run 1
  has one real critical error in each direction that no gate caught. The critic marked
  each critical in all 3 of its calls:
  - `life-act-s125-en-th`: "officer" dropped from a list of exempt persons;
  - `life-act-s86.2-i06-th-en`: an exception clause added that is not in the source.

  Neither recurs in the other three runs or on the held-out set.
- **COMET hardly separates the LLM systems.** Tuned is +3 over Google and DeepL, but
  within 0.5 of `plain` en→th.
- **en→th major errors as scored (1.36 / 2.73) are mostly a scorer artefact,** PAR-226:
  a misaligned Thai boundary turns one moved clause into an omission plus an addition,
  and the reference gets the same errors. Read by hand, round 3 estimated 0.19 per 500
  words.

## Held-out next to tuning (tuned configuration)

The 25-item-per-direction held-out set was not used in tuning (PAR-212).

| Pair | Set | L1 failed | Adherence | Consistency | COMET | Major /500w | Minor /500w | Critical | Overall |
|---|---|---|---|---|---|---|---|---|---|
| en→th | tuning (runs 1–4) | 0 in all 4 | 100.0 | 96.0 | 92.4–92.7 | 1.36–2.73 | 1.62–3.18 | 1 / 0 / 0 / 0 | 95.6–97.1 |
| en→th | held-out | 0 | 96.8 | 81.8 | 92.8 | 0.45 | 3.16 | 0 | 95.5 |
| th→en | tuning (runs 1–4) | 0 in all 4 | 98.8–99.0 | 94.3 | 87.3–87.7 | 0.17–0.84 | 2.96–3.52 | 1 / 0 / 0 / 0 | 95.2–96.6 |
| th→en | held-out | 0 | 96.5 | 90.9 | 88.3 | 0.00 | 3.93 | 0 | 96.7 (about 95.5 per unit, see above) |

- **No layer is significantly worse on the held-out set** (PAR-212, unpaired bootstrap).
  There is no sign of overfitting.
- **The lower held-out adherence and consistency were read item by item.** None is a
  model error. They are checker artefacts:
  - nested terms;
  - labels in another sense;
  - คณะกรรมการ counted inside the names of other committees;
  - a plural.

  With 11 repeated terms en→th, two terms move consistency by 18 points.

## Targets, per direction

The PAR-198 targets, each pinned to its scorecard field before the baseline (PAR-204).
Each value is the tuned configuration on the tuning set (the range over runs 1–4), with
the held-out value in brackets. "As scored" means the miss was read by hand and is a checker
artefact, not a model error.

**en→th**

| Target | Starting | Stretch | Value: tuning (held-out) | Starting met | Stretch met |
|---|---|---|---|---|---|
| L1 critical gate failures | 0 | 0, holding across every version | 0 in all 4 (0) | yes | yes for the gates; but one MQM critical no gate caught (run 1) |
| L2 adherence | ≥ 95% | ≥ 99% | 100.0 (96.8) | yes | tuning yes, held-out no (as scored) |
| L2 consistency | ≥ 95% | ~100% | 96.0 (81.8) | tuning yes, held-out no (as scored) | no |
| L4 major errors | ≤ 1.0 /500w | ≤ 0.5 /500w | 1.36–2.73 (0.45) | **no, as scored** (PAR-226; ~0.19 by hand) | held-out only |
| L4 minor errors | ≤ 5 /500w | — | 1.62–3.18 (3.16) | yes | — |
| L3 COMET | ≥ best external (DeepL 89.5) | above `plain`, paired interval excluding 0, both directions | 92.4–92.7 (92.8) | yes (+3.0 [+2.1, +4.0] vs DeepL) | **no**: +0.5 [−0.3, +1.3] vs `plain` |
| No edits needed | ~80% | ≥ 90% | 60% [31%, 83%], 6/10, **baseline `full` only** (self-review) | **no** (not measured on tuned) | no |
| Overall | no absolute target; must rise | — | 95.6–97.1 (95.5); +1.2 [−0.2, +3.1] vs baseline `full` | up, not beyond noise | — |

**th→en**

| Target | Starting | Stretch | Value: tuning (held-out) | Starting met | Stretch met |
|---|---|---|---|---|---|
| L1 critical gate failures | 0 | 0, holding across every version | 0 in all 4 (0) | yes | yes for the gates; but one MQM critical no gate caught (run 1) |
| L2 adherence | ≥ 95% | ≥ 99% | 98.8–99.0 (96.5) | yes | in 2 of 4 runs |
| L2 consistency | ≥ 95% | ~100% | 94.3 (90.9) | **no, as scored**: one term in s87, the reference's own wording | no |
| L4 major errors | ≤ 1.0 /500w | ≤ 0.5 /500w | 0.17–0.84 (0.00) | yes | in 3 of 4 runs and held-out |
| L4 minor errors | ≤ 5 /500w | — | 2.96–3.52 (3.93) | yes | — |
| L3 COMET | ≥ best external (Google 85.6) | as en→th | 87.3–87.7 (88.3) | yes (+2.0 [+1.4, +2.6] vs Google) | no (needs both directions; th→en alone is +0.6 [+0.1, +1.1]) |
| No edits needed | ~80% | ≥ 90% | 50% [24%, 76%], 5/10, **baseline `full` only**, **LLM-graded** | **no** (not measured on tuned) | no |
| Overall | no absolute target; must rise | — | 95.2–96.6 (96.7); +0.2 [−0.6, +1.0] vs baseline `full` | up, not beyond noise | — |

**Summary.**

- **Met in both directions:** zero L1 failures, adherence, minor errors and the COMET
  starting target.
- **Met as read by hand, not as scored:** en→th major errors and th→en consistency.
  The scorer's misses are artefacts, and they are filed (PAR-226) or explained (s87).
- **Not met:** the COMET stretch, and "no edits needed".
  - "No edits needed" was measured only on baseline `full`. All 4 of its en→th
    rejections are one style point, Arabic digits in Thai. The tuned configuration
    was not graded.

**Stop criteria for prompt tuning** (PAR-198):

- **0 critical errors: met in 3 of 4 tuning runs, not in all.** No run fails an L1 gate.
  Round 3's run 1 has two real critical errors that no gate caught (above). PAR-209's two
  runs and the held-out run have none.
- **Terminology ≥ 95%: met** on the labels.
- **"Further prompt changes move scores less than noise": not tested.** Round 3 made one
  prompt change, and no later round followed.

## Targets changed since the baseline

- **COMET stretch** (2026-11-28, after the baseline). "More than 3 points above `plain`"
  became "above `plain` with a 95% paired interval that excludes 0, in both
  directions". COMET moves far less per item than the 3-point noise threshold assumed:
  all four baseline systems were within 3.5 points of each other.

No other target value changed. Three measurement changes move values without changing a
target:

- **th→en targets are judged as en-US from round 3 on** (PAR-208). The corpus and the
  glossary are US-spelled.
- **L2 counts the labelled terms** (PAR-225), with the nested-term rule.
- **The facts gate reads "2510 B.E." and "2510 (1967)" as dates** (PAR-224).

**Also decided in the epic:**

- **The composite weights were reviewed against the reviewer ratings and kept**
  (PAR-210).
- **The L4 judge is Advisory** (PAR-205).
- **The cheapest model that meets the targets is not established.** Sonnet 5.5 was
  chosen over Hy-MT2-7B (PAR-209). Haiku 5.5 was not run, by the owner's choice.

## Reproduce

```bash
for r in 20261128T030631Z 20261206T034335Z 20261206T035630Z 20261206T055709Z \
         20261206T060613Z 20261206T072210Z; do
  cp -r runs/$r <scratch>/rescored-$r
  uv run --extra comet parlance eval-score <scratch>/rescored-$r --no-critic   # version 3, no model call
done
B=docs/results/2026-11-28-tuning-baseline-oic-v0.3
M=docs/results/2026-12-06-model-selection-oic-v0.3
R=docs/results/2026-12-06-tuning-r3-oic-v0.3
H=docs/results/2026-12-06-held-out-oic-v0.3/run-final
V='llm[domain+glossary+register+context+memory+stable_prefix]'
uv run python docs/results/2026-12-19-tuning-report-oic-v0.3/report_tables.py \
  docs/results/2026-12-19-tuning-report-oic-v0.3/tables.json \
  --system "google=$B::<scratch>/rescored-20261128T030631Z::google" \
  --system "deepl=$B::<scratch>/rescored-20261128T030631Z::deepl" \
  --system "plain=$B::<scratch>/rescored-20261128T030631Z::plain" \
  --system "baseline_full=$B::<scratch>/rescored-20261128T030631Z::full" \
  --system "tuned=$R/run-1::<scratch>/rescored-20261206T034335Z::$V" \
  --system "tuned=$R/run-2::<scratch>/rescored-20261206T035630Z::$V" \
  --system "tuned=$M/run-1::<scratch>/rescored-20261206T055709Z::$V" \
  --system "tuned=$M/run-2::<scratch>/rescored-20261206T060613Z::$V" \
  --system "tuned_held_out=$H::<scratch>/rescored-20261206T072210Z::$V" \
  --compare tuned:google --compare tuned:deepl --compare tuned:plain --compare tuned:baseline_full
```

The run folders are git-ignored. `tables.json` holds scores only, no text.
