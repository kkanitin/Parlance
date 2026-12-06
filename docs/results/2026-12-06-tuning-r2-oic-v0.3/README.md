# Tuning round 2: terminology on the v0.3 tuning set (PAR-207)

Round 2 of quality tuning (PAR-198) targets L2. Glossary adherence should be ≥ 95%
(stretch ≥ 99%) and term consistency ≥ 95% (stretch ~100%), per direction, measured on
the independently labelled v0.3 terms. L1 must stay at 0.

> The v0.3 references were reviewed by an LLM, not a native speaker (PAR-21, PAR-200),
> and the set is **statute text only** (Thai insurance acts). The term labels were set
> by rule and checked by an LLM (PAR-200).

## Result

**No change was tried, and no new run was made.** The one target `full` missed,
en→th adherence at 92.7 and 92.5, is a gap in the measurement: none of its misses is a
terminology error by the model. Measured on the labels, as the target asks, `full`
meets both L2 targets in both directions.

The scorer doesn't measure on the labels; it re-matches the whole glossary against the
source. That is reported as **PAR-225** under the scoring epic, and the scorer is not
changed here.

| Pair | Run | Adherence (scorer, L2) | Adherence on the labels (eval Term acc.) | Consistency | L1 |
|---|---|---|---|---|---|
| en→th | 1: PAR-204 baseline `20261128T030631Z` | 92.7 | **97.6** (165 / 169) | 96.0 | 0 |
| en→th | 2: PAR-206 re-run `20261206T030225Z` | 92.5 | **97.0** (164 / 169) | 96.0 | 0 |
| th→en | 1 | 95.7 | **99.0** (206 / 208) | 100.0 | 0 (1 false positive, PAR-224) |
| th→en | 2 | 95.7 | **99.0** (206 / 208) | 100.0 | 0 (1 false positive, PAR-224) |

"On the labels" is a micro-average over each item's `expected_terms`. Every label miss
left is listed below, and none of them is a terminology error. The ≥ 99% stretch target
is met th→en. en→th misses it only because of those checker artefacts.

## Where the scorer's en→th misses come from

These are all 11 misses of run 1, plus one from run 2. Labelled means the v0.3 item lists
the term in `expected_terms`.

| Item | Term | Labelled | What the output does | Why it counts as missed |
|---|---|---|---|---|
| s33-i15, s87.2-i03, s125 | office → สำนักงาน | no | renders "officers" or "officer" correctly (ผู้บริหาร, เจ้าหน้าที่, ผู้ดำเนินการ) | "office" is matched inside "officer(s)" |
| s87.3-intro | office → สำนักงาน | no | "removed from his office" → พ้นจากตำแหน่ง, which is correct | "office" here means a post. PAR-200 dropped it from the labels (commit `e2b9118`) |
| s07 | Registrar → นายทะเบียน | no | the source has no "Registrar" | a fuzzy match (score 94) on another word |
| s35-intro | qualifications → คุณสมบัติ | no | "bachelor's degree or higher qualification" → สำเร็จการศึกษาไม่ต่ำกว่าปริญญาตรี | the sense is a degree (the reference has คุณวุฒิ), not the glossary's คุณสมบัติ |
| s71 (run 2) | power → มีอำนาจ | yes | "power of attorney" → หนังสือมอบอำนาจ, as in the reference | a wrong-sense label: "power of attorney" is not "power" |
| s77 | life insurance agent / broker | yes | has ใบอนุญาตเป็นตัวแทนประกันชีวิต and ใบอนุญาตเป็นนายหน้าประกันชีวิต | the target span is credited only to the longer glossary term "life insurance agent/broker license", which the source wording ("licenses to be a life insurance agent") does not match |
| s98 | paragraph → วรรค | yes | has วรรคหนึ่ง | the span is credited only to "first paragraph" |
| s115-i03 | office, commission | office yes | has สำนักงานคณะกรรมการกำกับและส่งเสริมการประกอบธุรกิจประกันภัย | the source typo "Commissionshall" stops the longer term "Office of Insurance Commission" matching, and the output's span is credited to it |

**th→en** meets the target on the scorer (95.7). It shows the same patterns:

- **Fuzzy matches on words the Thai source doesn't contain:** `license` in s17 and
  s51-i04, and `financial statement` in s88-i02.
- **A longer source phrase:** in s23, `rules, procedures, and conditions` is matched on
  "หลักเกณฑ์ วิธีการ เงื่อนไข และสัดส่วน". The output's "rules, procedures, conditions, and
  ratios" is correct.
- **The output's span is credited to the longer terms:** in s17, `office` is credited
  to "branch office" and "head office".
- **One unexplained miss:** in s77, `years` counts as missed although the output has
  "five years". It is left for PAR-225 to trace.

## What this means

- **There is nothing for a prompt, glossary or memory change to fix in round 2.**
  - Every scorer miss is either a term the labels leave out on purpose or a correct
    rendering the checker doesn't credit.
  - Raising the scorer's number would mean making the model write สำนักงาน for
    "officers" or for a post.
  - Changing glossary v2 would also change the published v0.3 dataset. The PAR-204,
    PAR-206 and Hy-MT2 runs cite its sha256.
- **The baseline write-up said L2 was "on the v0.3 source-rule labels".** That was
  wrong. It is corrected in the [baseline README](../2026-11-28-tuning-baseline-oic-v0.3/README.md)
  and in `docs/results.md`.
- **Once PAR-225 is fixed,** re-score the PAR-204 and PAR-206 runs. The deterministic
  layers need no new translation and no critic. Then check that the scorer's adherence
  matches the label numbers above.
- **One label is wrong:** `power` on "power of attorney" (`life-act-s71-en-th`). It is
  left in v0.3 and can be fixed in the next dataset version.

## Re-scored after the scorer fix (PAR-225)

PAR-225 changed L2 in two ways:

- It counts each item's labelled `expected_terms` instead of re-matching the glossary.
- When the source has only the shorter of two nested terms, it credits a target span
  inside the longer glossary term to the shorter one. A longer term counts only if its
  source term contains the shorter one's, so 被保険者 is still never a hit for 保険者.

Both runs were re-scored on copies of their run folders, with the deterministic layers
only (`eval-score --no-critic`, no model call). The committed scorecards and
`docs/results/accepted-runs.json` are left as they were, so the accepted run's L2 still
uses the old rule.

| Pair | Run | Scorer before (item mean) | Scorer after (item mean) | Scorer after (terms) | On the labels (eval Term acc.) |
|---|---|---|---|---|---|
| en→th | 1: PAR-204 `20261128T030631Z` | 92.7 | **100.0** | 169 / 169 | 97.6 (165 / 169) |
| en→th | 2: PAR-206 `20261206T030225Z` | 92.5 | **99.8** | 168 / 169 | 97.0 (164 / 169) |
| th→en | 1 | 95.7 | **99.5** | 206 / 208 | 99.0 (206 / 208) |
| th→en | 2 | 95.7 | **99.5** | 206 / 208 | 99.0 (206 / 208) |

Every variant of run 1, item means (before → after):

| Pair | google | deepl | plain | **full** |
|---|---|---|---|---|
| en→th | 80.5 → 85.9 | 76.4 → 81.4 | 87.7 → 95.1 | **92.7 → 100.0** |
| th→en | 79.3 → 83.0 | 73.9 → 77.5 | 78.7 → 82.5 | **95.7 → 99.5** |

So `plain` en→th now meets the ≥ 95% target as well. `full` still leads `plain` by
4.9 points en→th and 17.0 th→en.

- **On every item, the scorer now gives the same adherence as the eval's check on its
  labels, except where the nested-term rule applies.** This was checked item by item, in
  every variant of both runs. The only items that differ are s77, s98 and s115-i03 en→th,
  in every variant, and the nested-term rule accounts for the difference. With it, the scorer stops
  missing the cause 2 and cause 3 terms, so en→th rises above Term acc.
- **These misses are left, and none is a model error:**
  - `power` on "power of attorney" (s71 en→th, run 2) is the wrong-sense label noted
    above.
  - `office` in s17 th→en: the item is labelled with "head office" and "branch office"
    too, so the source has the longer terms, and the output's spans count for them.
  - `years` in s77 th→en: the Thai ปี appears twice. "หนึ่งปี" is rendered "one year", in
    the singular, which the glossary's "years" doesn't match. "ห้าปี" is rendered "five
    years", and that span counts for the labelled longer term `five years`. This was the
    unexplained miss above.
- **On the scorer, `full` now meets the ≥ 95% adherence target and the ≥ 99% stretch
  target in both directions.** Consistency and L1 are unchanged.

## Method

- **Runs:** no new run. The analysis uses the outputs of the PAR-204 baseline
  (`20261128T030631Z`) and the PAR-206 re-run (`20261206T030225Z`), Sonnet 5.5 `full`.
- **Scorer misses:** reproduced with `TerminologyChecker` on each output against glossary
  v2. This is the check `scoring/terminology.py` uses, and it gives exactly 92.7 and
  92.5.
- **Label numbers:** the eval's term check, scored on each item's `expected_terms`. It
  is the same as Term acc. in each run's `summary.md` (98% and 97% en→th, 99% th→en).
- **Spend:** none.
