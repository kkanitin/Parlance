# Naturalness ablation on TH↔EN, and a generality check on en↔ja and en↔vi (PAR-221)

PAR-221 (epic PAR-217) measures what the `naturalize` rewrite (PAR-220) and the Thai
translationese pack (PAR-219) do to how native the output reads, and what they cost in
accuracy, speed and money. It feeds the go/no-go decision in PAR-222.

> **Scope.**
> - **TH↔EN:** `oic-insurance-acts` v0.3 tuning set, statute text, 50 items per direction.
>   The references were **reviewed by an LLM, not a native speaker** (v0.2's review,
>   PAR-21; v0.3 adds glossary v2 and labels set by rule). They play no part in the
>   naturalness result, which compares outputs with each other.
> - **en↔ja and en↔vi:** the committed S subsets of `jlt-insurance-acts` v0.1 and
>   `fleurs-vi-en` v0.1 (general domain), about 25 items per direction, **unreviewed**.
>   As for the PAR-212 spot check, only the direction and critical errors are reported
>   for them, and **no quality claim is made**. They are never averaged with TH↔EN.
> - **The naturalness judge is an LLM** (Opus 5.5, `naturalness.v1`). Its preference was
>   checked on a small blind sample only ([spot check](#spot-check)): en→th by the project
>   owner (a self-review, not an independent native review), th→en by another LLM.
> - **Added later (PAR-232):** on 30 more en→th items the judge agreed with the owner on 14
>   of 24 decided items and leaned to the rewrite, so it is
>   [not trusted for en→th](../2026-12-21-naturalness-judge-check-th/README.md).
> - **The L4 critic is Advisory** (PAR-205): an MQM difference is a hint, not a
>   measurement to act on alone.
> - **The Thai pack is unreviewed** (`th.v1`, PAR-219).

## Result

**The general rewrite makes th→en and Vietnamese read clearly more native, and en→th not
at all. The Thai pack adds no naturalness, and its output moves further from the
reference (chrF −1.6, just significant). The rewrite also changes the meaning of some
sentences: clearly on th→en and Vietnamese, and on en→th when each rewrite is set against
its own draft, most of all with the pack. The accuracy guard catches none of those
changes.**

| Done-when (epic PAR-217) | Result |
|---|---|
| Naturalness improves on TH↔EN beyond noise, in both directions | **th→en only.** th→en: rewrite win rate 81.0 [71.0, 89.7], p < 0.001. en→th: 46.7 [36.3, 57.3], no difference. |
| … with 0 new L1 critical failures | **Met.** No naturalize variant fails an L1 gate (the baseline has 1, en→th). |
| … and no L2 regression | **Met.** Adherence 100 / 99.2–99.5, consistency the same or higher. |
| The general rewrite alone improves naturalness on a non-Thai pair | **Met on Vietnamese**, both directions (87.3 and 91.3). Japanese: no difference against variant 1. Against its own draft, ja→en gains (67.4). |
| Token and latency cost reported against the gain | Reported [below](#rewrite-acceptance-speed-and-cost): about 2× the calls, 1.8–2.7× the time and 1.6–2.1× the cost per segment. |
| A native spot check agrees with the judge's direction | **Partly, on a small sample.** en→th (owner self-review): agrees on 6 of 9 decided items; the reviewer leans to the rewrite slightly (55) where the judge leans away (35). Neither is a clear win, as in the full result. th→en (LLM-graded, not native): 8 of 8. See [spot check](#spot-check). |

**The meaning changes are the main finding.** The rewrite never sees the source (PAR-220's
design), and on th→en it replaces legal wording with familiar legal-English phrases that
say something else. The judge flagged 11 of 50 th→en items as changed in meaning with the
rewrite, against 1 without it. In the four items read by hand, every flag was real:

| Item | What the rewrite changed | L1 gates | Critic |
|---|---|---|---|
| `life-act-s27.4-th-en` | "prohibited from using … in accordance with the rules" → "shall not use … **except** in accordance with the rules": an exception the source does not have | pass | major |
| `life-act-s70.1-th-en` | "jointly liable" → "**jointly and severally** liable": a different liability | pass | **no error** |
| `life-act-s86.2-i07-th-en` | "political official" → "**politically exposed person**": a different legal category | pass | major |
| `life-act-s87-th-en` | "holding of office, vacating of office" → "**appointment, removal** from office": narrower | pass | minor |

Variant 3 also wrote a clause into `life-act-s115-i03-th-en` that is not in the source:
"… shall be liable to the same penalty". Its draft was ungrammatical, and the rewrite
completed it from what statutes usually say. The critic marked it critical in all 3 of
its calls. No gate fired.

The guard checks numbers, identifiers, negation, omission by length, format and glossary
terms (PAR-188 L1 and L2). A paraphrase that keeps all of those and changes the law is
invisible to it. The critic sees some of these changes, but not all, and it only scores.
It never stops a rewrite.

## Setup

**Variants**, each run once in the same eval run on the same items:

1. **Baseline:** the tuned PAR-198 configuration. Sonnet 5.5 at temperature 0,
   `domain,glossary,register,context,memory,stable_prefix` on `translate.v3`
   (`PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`), English targets as en-US, each set's own
   glossary and translation memory.
2. **+ general rewrite:** variant 1 + `naturalize` (`naturalize.v2`, no pack).
3. **+ general rewrite + Thai pack:** variant 2 + `language_pack` (`th.v1@0d23b6f9`,
   unreviewed). TH↔EN only. The pack is the target language's, so it changes only en→th.
   On th→en, variants 3 and 2 have the same settings, and the 3-vs-2 row is a
   **noise control**: it should show no difference, and does.

**Naturalness judge:** `eval-naturalness`, Opus 5.5, `naturalness.v1@f6c6b862`, 3 repeats
per item with the order shuffled from seed 20261107, layout kept (both sides come from
the pipeline). Genre: "insurance legislation" for TH↔EN and ja; "informational prose
(news, travel guides, encyclopedia)" for the FLEURS vi text.

**Two comparisons for the rewrite:**

- **Against the variant before it (2 vs 1, 3 vs 2):** what the ticket asks. Each side has
  its own draft, and the drafts differ from run to run even at temperature 0, so this
  mixes draft noise with the rewrite's effect.
- **Against its own draft:** the same variant's text before the rewrite
  (`TranslationResult.naturalize.draft`), through a copy of the run that holds the drafts
  ([`draft_run.py`](draft_run.py)). Only the rewrite differs. Segments the rewrite left
  alone are identical, and the judge counts identical texts as ties with no call.

**Scoring:** `eval-score` with the critic (Opus 5.5, `critique.v2`, 3 calls per item) on
TH↔EN; `eval-score --no-critic` on ja and vi (L1 gates only, as PAR-212). COMET
`Unbabel/wmt22-comet-da`. `eval-compare` for paired differences.

The default comparisons of an eval run now include each naturalize variant against the
same features without `naturalize`, and each `language_pack` variant against the same
features without the pack (this ticket's code change).

## Naturalness

B's win rate counts a tie as half; the interval is a 95% bootstrap over items, and p
tests against no preference (50). "Meaning %" is the share of items where the judge said
that side changed the meaning in at least half of its repeats.

| Set | Pair | B | A | Items | B win rate | Interval | p | Ties % | First shown won % | A meaning % | B meaning % | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| th-v0.3 | en→th | 2 | 1 | 50 | 46.7 | [36.3, 57.3] | 0.591 | 20.0 | 51.7 | 10.0 | 10.0 | no difference |
| th-v0.3 | th→en | 2 | 1 | 50 | **81.0** | [71.0, 89.7] | <0.001 | 7.3 | 50.4 | 2.0 | **22.0** | **2 reads more native** |
| th-v0.3 | en→th | 3 | 2 | 50 | 51.7 | [39.3, 62.3] | 0.824 | 15.3 | 52.0 | 6.0 | 12.0 | no difference |
| th-v0.3 | th→en | 3 | 2 | 50 | 44.7 | [33.7, 56.3] | 0.423 | 21.3 | 39.8 | 20.0 | 10.0 | no difference (control) |
| th-v0.3 | en→th | 2 | own draft | 50 | 55.7 | [46.0, 65.3] | 0.293 | 38.0 | 41.9 | 4.0 | 8.0 | no difference |
| th-v0.3 | th→en | 2 | own draft | 50 | **80.3** | [71.3, 88.3] | <0.001 | 12.7 | 53.4 | 0.0 | **18.0** | **rewrite reads more native** |
| th-v0.3 | en→th | 3 | own draft | 50 | 52.0 | [42.3, 62.3] | 0.757 | 36.0 | 51.0 | 2.0 | 16.0 | no difference |
| th-v0.3 | th→en | 3 | own draft | 50 | **80.3** | [71.0, 89.7] | <0.001 | 16.7 | 50.4 | 0.0 | 14.0 | **rewrite reads more native** |
| ja-v0.1 | en→ja | 2 | 1 | 26 | 55.1 | [41.7, 68.6] | 0.593 | 46.2 | 52.4 | 0.0 | 0.0 | no difference |
| ja-v0.1 | ja→en | 2 | 1 | 24 | 52.8 | [38.2, 68.8] | 0.800 | 11.1 | 50.0 | 8.3 | 4.2 | no difference |
| ja-v0.1 | en→ja | 2 | own draft | 26 | 49.4 | [39.7, 59.6] | 1.000 | 70.5 | 39.1 | 0.0 | 0.0 | no difference |
| ja-v0.1 | ja→en | 2 | own draft | 24 | **67.4** | [56.2, 79.2] | 0.011 | 56.9 | 51.6 | 0.0 | 4.2 | **rewrite reads more native** |
| vi-v0.1 | en→vi | 2 | 1 | 25 | **87.3** | [76.7, 97.3] | <0.001 | 4.0 | 41.7 | 4.0 | **28.0** | **2 reads more native** |
| vi-v0.1 | vi→en | 2 | 1 | 25 | **91.3** | [83.3, 98.0] | <0.001 | 17.3 | 59.7 | 4.0 | 16.0 | **2 reads more native** |
| vi-v0.1 | en→vi | 2 | own draft | 25 | **92.7** | [86.7, 98.7] | <0.001 | 9.3 | 38.2 | 0.0 | 20.0 | **rewrite reads more native** |
| vi-v0.1 | vi→en | 2 | own draft | 25 | **87.3** | [78.7, 94.0] | <0.001 | 25.3 | 58.9 | 0.0 | 20.0 | **rewrite reads more native** |

How to read it:

- **th→en: a large, clear gain,** the same against variant 1 and against the rewrite's
  own draft (81.0 and 80.3), so it is the rewrite's doing, not draft noise.
- **en→th: no gain, with or without the pack.** The rewrite changed 53 of 88 segments,
  but the judge prefers neither side. A strong Thai statute draft seems to leave little to
  fix. The pack's regex pattern rate falls from 3.1 to 2.7 to 2.3 hits per 1,000
  English-side words (8, 7 and 6 hits), too few to mean anything. **What a pack is worth
  is not shown on this set.** PAR-233 later ran the same rewrite on general-domain Thai
  (FLEURS, unreviewed): there it wins 88.2 [82.4, 93.6] against its own draft, so the
  en→th result here does not hold for Thai in general. It may come from the statute text
  or partly from the judge's genre instruction, which differed between the two sets
  ([write-up](../2026-12-20-naturalness-general-th-fleurs-v0.1/README.md)).
- **The th→en 3-vs-2 control behaves:** 44.7 with an interval across 50. The judge's
  run-to-run noise on 50 items spans about ±11 points.
- **Position bias is small:** the text shown first won 39.8–59.7% of the time.
- **Japanese:** no difference against variant 1. Against its own draft, ja→en gains
  (67.4, mostly ties: 16 of 28 rewrites were rejected by the guard). en→ja rewrote only 8
  of 27 segments.
- **Vietnamese: the largest gain,** 87–93 in both directions and both comparisons, on
  general-domain FLEURS text. It also has the highest meaning-change share (16–28%), see
  [below](#meaning-changes).

## Accuracy: the no-regression check (TH↔EN)

| Pair | Variant | L1 failed | Adherence | Consistency | COMET | MQM | Major /500w | Minor /500w | Critical items | Overall |
|---|---|---|---|---|---|---|---|---|---|---|
| en→th | 1 baseline | 1 | 100.0 | 96.0 | 92.4 | 97.2 | 1.82 | 2.92 | 0 | 94.8 |
| en→th | 2 + rewrite | 0 | 100.0 | 96.0 | 92.3 | 96.7 | 1.75 | 2.79 | 1 | 96.3 |
| en→th | 3 + rewrite + pack | 0 | 100.0 | 96.0 | 92.1 | 95.7 | 1.75 | 2.01 | 0 | 95.6 |
| th→en | 1 baseline | 0 | 98.3 | 91.4 | 87.6 | 98.9 | 0.28 | 3.01 | 0 | 96.4 |
| th→en | 2 + rewrite | 0 | 99.2 | 97.1 | 87.1 | 97.9 | **0.78** | 3.74 | 0 | 95.8 |
| th→en | 3 + rewrite + pack | 0 | 99.5 | 97.1 | 86.7 | 98.2 | **1.00** | 3.40 | 1 | 96.1 |

"Critical items" counts items whose mean MQM critical errors over the critic's 3 calls is
at least 0.5. Paired differences, B minus A, with a 95% bootstrap interval (none is
significant after correction):

| Pair | Comparison | COMET | MQM | Major /500w | Minor /500w | Overall |
|---|---|---|---|---|---|---|
| en→th | 2 − 1 | −0.14 [−0.87, +0.49] | −0.55 [−2.95, +1.43] | −0.06 [−1.18, +1.26] | −0.13 [−1.61, +1.43] | +1.50 [−1.35, +6.39] |
| th→en | 2 − 1 | −0.52 [−1.14, +0.08] | −0.95 [−3.28, +0.49] | +0.50 [−0.19, +1.19] | +0.73 [−0.90, +2.24] | −0.63 [−2.39, +0.43] |
| en→th | 3 − 2 | −0.17 [−0.89, +0.63] | −0.95 [−3.88, +1.89] | +0.00 [−1.02, +1.11] | −0.78 [−2.41, +0.53] | −0.70 [−2.61, +1.03] |
| th→en | 3 − 2 | −0.35 [−0.96, +0.25] | +0.22 [−1.57, +2.58] | +0.22 [−0.56, +0.94] | −0.33 [−2.15, +1.35] | +0.34 [−0.83, +2.02] |

- **L1 and L2 hold.** No naturalize variant fails an L1 gate. The baseline's one failure
  (`life-act-s128-en-th`, facts and identifiers) is in the draft, not a rewrite.
  Terminology consistency rises on th→en (91.4 → 97.1): the rewrite evens out wording.
- **COMET falls a little, as expected,** by 0.1–0.5. None of these drops is significant.
  chrF, from the eval summary, falls 4.1 points on th→en (significant): the rewrite moves
  the wording away from the reference. On en→th the rewrite alone barely moves it
  (−0.4 [−1.6, +0.7]), but the pack does: variant 3 minus variant 2 is
  −1.6 [−2.9, −0.3], p 0.050, significant after correction. chrF measures distance from
  LLM-reviewed references, so this is a hint of a cost, not a quality verdict.
- **th→en major errors rise, 0.28 → 0.78 → 1.00 per 500 words.** The interval of 2 − 1
  still includes 0 on 50 items. With the meaning changes below, it reads as a real cost.
- **The critical items:** in variant 3 th→en, the invented clause in
  `life-act-s115-i03-th-en` ([above](#result)). In variant 2 en→th,
  `life-act-s71-en-th`: its draft already had a garbled "whether or not … is not in the
  form" condition, and the rewrite kept it.

### Meaning changes

Items the judge says variant 2 changed the meaning of, in at least half of its repeats,
against what scoring saw on the same items:

| Set | Pair | Judged | Variant 2 flagged | Variant 1 flagged | Flagged with an L1 failure | Flagged with MQM major or critical |
|---|---|---|---|---|---|---|
| th-v0.3 | en→th | 50 | 5 | 5 | 0 | 1/5 |
| th-v0.3 | th→en | 50 | **11** | 1 | 0 | 2/11 |
| ja-v0.1 | en→ja | 26 | 0 | 0 | 0 | no critic |
| ja-v0.1 | ja→en | 24 | 1 | 2 | 0 | no critic |
| vi-v0.1 | en→vi | 25 | **7** | 1 | 1 (the PAR-212 time-format false positive) | no critic |
| vi-v0.1 | vi→en | 25 | **4** | 1 | 0 | no critic |

- **en→th: as many flags against variant 1 (5 and 5), but more against the rewrite's own
  draft, most of all with the pack.** Variant 2's rewrites are flagged on 4 items against
  2 for their drafts, and variant 3's on 8 against 1 (the own-draft rows of the
  [naturalness table](#naturalness): meaning % 8.0 / 4.0 and 16.0 / 2.0). Variant 3
  against variant 2 is 6 against 3. The own-draft comparison is the cleaner one: in 2 vs 1
  the two drafts also differ ([setup](#setup)). The en→th flags were not read by hand, so
  they are a warning sign, not a measured error rate.
- **th→en and vi:** many more flags with the rewrite. On th→en, 4 of the 11 were read by
  hand ([table above](#result)), and all 4 change the legal meaning. The critic marked 2
  of the 11 as major. The L1 gates caught none of them.
- **The Vietnamese flags were not read by hand.** The set is unreviewed, so they are a
  warning sign only, not a measured error rate.

## Rewrite acceptance, speed and cost

| Set | Pair | Variant | Segments | Rewritten | Accepted | Rejected (reasons) | Segment ms p50 | Calls / segment | Output tokens / segment | USD / 1k segments |
|---|---|---|---|---|---|---|---|---|---|---|
| th-v0.3 | en→th | 1 | 88 | – | – | – | 1229 | 0.57 | 162 | 2.93 |
| th-v0.3 | en→th | 2 | 88 | 53 | 50 (94%) | 3 (negation 2, facts 1, identifiers 1) | 2509 | 1.14 | 307 | 5.15 |
| th-v0.3 | en→th | 3 | 88 | 56 | 53 (95%) | 3 (negation 2, facts 1, identifiers 1) | 2649 | 1.14 | 296 | 4.67 |
| th-v0.3 | th→en | 1 | 111 | – | – | – | 1288 | 0.45 | 64 | 1.45 |
| th-v0.3 | th→en | 2 | 111 | 102 | 91 (89%) | 11 (terms 10, length 1) | 2341 | 0.90 | 135 | 2.63 |
| th-v0.3 | th→en | 3 | 111 | 99 | 88 (89%) | 11 (terms 11) | 2380 | 0.90 | 140 | 2.69 |
| ja-v0.1 | en→ja | 2 | 27 | 8 | 8 (100%) | 0 | 3284 (1697) | 1.93 | 216 | 5.11 (2.67) |
| ja-v0.1 | ja→en | 2 | 28 | 28 | 12 (43%) | 16 (terms 15, identifiers 1, negation 1) | 2560 (1075) | 1.71 | 141 | 3.25 (1.94) |
| vi-v0.1 | en→vi | 2 | 27 | 26 | 25 (96%) | 1 (terms 1) | 3084 (1679) | 1.85 | 195 | 3.73 (1.87) |
| vi-v0.1 | vi→en | 2 | 31 | 23 | 22 (96%) | 1 (negation 1) | 2298 (841) | 1.61 | 84 | 2.22 (1.07) |

ja and vi show variant 1's figure in brackets. Acceptance is accepted / rewritten.

- **The rewrite doubles the calls** (one rewrite call per item on top of the draft) and
  roughly doubles the time per segment (1.8–2.7×) and the cost (1.6–2.1×).
- **Acceptance is high, 89–100%, except ja→en (43%),** where most rewrites lost a
  glossary term. A high acceptance rate is not a safety measure: the rewrites the guard
  accepted include every meaning change above.
- **What the gain costs:** on th→en, about $1.2 more per 1,000 segments and 1.1 s more per
  segment buy a win rate of 81. On en→th, $1.7–2.2 more per 1,000 segments buy nothing
  the judge can see.

## Spot check

10 items per direction were drawn at random (seed 20261220) from the items of variant 2
against variant 1 whose two texts differ: 46 en→th and 48 th→en. The draw was made from
all 50 per direction, which held 6 pairs of identical texts that the judge counts as ties
without a call. None was drawn, so the sheet and its grades stand. `spot_check.py` now
leaves those pairs out, so the seed no longer reproduces this sheet. The grader saw the source and the two outputs in random order, not
told which was the rewrite, and picked the one that reads more native (or a tie). Grades
were taken before the key was opened. The th→en grader had seen the judge's vote counts
per row number, but not which text was which, so not which side the judge took.

| Direction | Grader | Agrees with judge | Both decided, agree | Grader picks (rewrite / baseline / tie) | Prefers the rewrite: grader / judge |
|---|---|---|---|---|---|
| en→th | project owner, **self-review** | 6 of 10 | 6 of 9 | 5 / 4 / 1 | 55 / 35 |
| th→en | Claude (Opus 5.5), **LLM-graded** | 9 of 10 | 8 of 8 | 7 / 1 / 2 | 80 / 80 |

"Prefers the rewrite" counts a tie as half; the judge's figure is the mean of its per-item
scores over 3 repeats.

- **en→th: neither the reviewer nor the judge finds a clear winner, but they disagree
  item by item.** Every disagreement goes the same way: on 3 items the reviewer preferred
  the rewrite where the judge preferred the baseline, and on 1 the reviewer saw a tie
  where the judge preferred the rewrite. With 10 items this is consistent with the full
  result (46.7, no difference). It does not show that the judge under-credits Thai
  rewrites, but it is a reason not to read the en→th result as "the rewrite makes Thai
  worse".
- **What the reviewer noted.** The rewrite's text won where its clause was restructured
  (the Commission as the subject instead of "the rate … increases") and where its phrasing
  of "anywhere except" was more idiomatic. It lost where it was plainer than a formal
  clause should be (เมื่อ instead of ในกรณีที่, a shorter closing phrase). The two
  outputs come from different drafts, so these are differences between the outputs, not
  necessarily edits the rewrite made. On one item
  both outputs kept a literal "correctly" (ให้ถูกต้อง) that a native drafter would drop:
  a pattern the Thai pack could cover.
- **The judge may weigh a trailing English semicolon.** On the two items where the texts
  differed in a final `;`, the judge preferred the text without it in 3 of 3 repeats each
  time, including the item the reviewer called clearly better *with* the semicolon. Two
  items prove nothing; worth a look when the judge is next calibrated.
- **th→en agreement is LLM against LLM** (the grader and the judge are the same model
  family), so it shows consistency, not that people agree. No native English reviewer
  graded th→en.

## What this means for PAR-222

These are findings for the go/no-go decision, not the decision itself:

- **The general rewrite works where the draft reads as translated** (th→en, Vietnamese)
  and gains nothing in naturalness where the draft already reads natively (en→th statute
  text). There the judge still flags some rewrites for meaning changes against their
  drafts (4 against 2).
- **It is not safe as an accuracy-preserving pass on legal text.** The source-blind design
  removes the source's pull on wording, as intended, and also removes the check on
  meaning. The L1/L2 guard cannot see a meaning change that keeps every number, term and
  negation. Making `naturalize` default-on for legal text would need a source-aware
  meaning check on each accepted rewrite first (for example the critic on rewritten
  segments, or a bilingual entailment check). PAR-237 later added one: a check that sees
  the source rejects all five changes above, and is now part of the naturalize pass
  ([write-up](../2026-12-20-naturalize-meaning-check-oic-v0.3/README.md)).
- **A language pack is not shown to help, and may cost accuracy.** On en→th, variant 3
  reads no more native than variant 2 (51.7, no difference). Its output is further from
  the reference (chrF −1.6 [−2.9, −0.3], p 0.050), and the judge flags its rewrites for
  meaning changes on 8 of 50 items against 1 for their drafts (variant 2: 4 against 2).
  Neither signal was checked by hand. The pack is unreviewed, and statute Thai may be the
  wrong genre for it.

## Other findings

- **The baseline leaked a model note into a statute translation.** Variant 1's
  `life-act-s115-i03-th-en` ends with "Correction to [1]: the sentence should read as
  follows." No gate and no warning flagged it; the critic counted one major error.
  `translate.v3` forbids notes, but nothing checks that its output has none.
- **Drafts are not identical across runs at temperature 0.** Variant 2's en→th rewrite
  changed nothing in 35 of 88 segments, yet 2 vs 1 still judged 50 of 50 items, because
  the two drafts differed. Comparisons between variants include this noise. The
  own-draft comparison removes it.

## Cost

| Step | Cost (USD) |
|---|---|
| Translation: TH↔EN, 3 variants × 100 items | 1.87 |
| Translation: ja and vi, 2 variants × 50 items each | 0.61 |
| Critic, TH↔EN, 300 items × 3 calls | 6.31 |
| Naturalness judge, TH↔EN (2 vs 1, 3 vs 2, 2 and 3 vs own draft) | 10.13 |
| Naturalness judge, ja and vi (2 vs 1, 2 vs own draft) | 3.07 |
| Smoke test of the chain (4 items) | about 0.25 |
| **Total** | **about 22.2** |

## Reproduce

```bash
B=domain,glossary,register,context,memory,stable_prefix
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run --extra comet parlance eval \
  --set data/public/v0.3/test_set.tuning.jsonl \
  --features $B --features $B,naturalize --features $B,naturalize,language_pack \
  --glossary-csv data/public/v0.3/glossary.csv \
  --memory-file data/public/v0.3/translation_memory.csv \
  --target-locale en-US --concurrency 8 --comet                     # 20261220T044639Z
for s in ja-v0.1 vi-v0.1; do                                         # 20261220T044641Z, 20261220T044836Z
  PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run --extra comet parlance eval \
    --set data/public/$s/test_set.s.jsonl --features $B --features $B,naturalize \
    --glossary-csv data/public/$s/glossary.csv \
    --memory-file data/public/$s/translation_memory.csv \
    --target-locale en-US --concurrency 8 --comet
done
uv run --extra comet parlance eval-score runs/20261220T044639Z \
  --glossary-csv data/public/v0.3/glossary.csv --judge-repeats 3 --concurrency 4
uv run --extra comet parlance eval-score runs/<ja or vi run> --no-critic \
  --glossary-csv data/public/<set>/glossary.csv
# naturalness: V1, V2, V3 are the three variant labels, llm[<features>]
uv run parlance eval-naturalness runs/<run> --against runs/<run> \
  --variant-a "$V1" --variant-b "$V2" --genre "insurance legislation" --concurrency 4
uv run parlance eval-naturalness runs/20261220T044639Z --against runs/20261220T044639Z \
  --variant-a "$V2" --variant-b "$V3" --genre "insurance legislation" --concurrency 4
uv run python docs/results/2026-12-20-naturalness-ablation-oic-v0.3/draft_run.py runs/<run>
uv run parlance eval-naturalness runs/<run> --against runs/<run>-drafts --variant "$V2" \
  --genre "insurance legislation" --concurrency 2   # vi: the FLEURS genre above
uv run parlance eval-compare <set folder> <set folder> --variant-a "$V1" --variant-b "$V2" \
  --out <set folder>/compare-2v1.json
uv run python docs/results/2026-12-20-naturalness-ablation-oic-v0.3/report_tables.py
```

Git `3616067` plus this folder's scripts. No rate-limit retries and no translation
errors in any run.

## Files

- **`th-v0.3/`**, **`ja-v0.1/`**, **`vi-v0.1/`**: per run `manifest.json`, `summary.md`,
  `comparisons.json`, `scorecard.json`, `scorecards.jsonl`, `speed.json`,
  `compare-*.json` (`eval-compare`) and `naturalness/` (the judge's reports and per-item
  counts, and the pattern rates). The naturalness files are renamed `<B>-vs-<A>` (`2-vs-1`,
  `3-vs-2`, `2-vs-draft`, `3-vs-draft`): `eval-naturalness`'s own names make the path too
  long for Windows. Ids and numbers only. The outputs stay in the
  git-ignored run folders.
- **[`report_tables.py`](report_tables.py)** builds every table above from those files,
  offline, and writes [`tables.json`](tables.json).
- **[`draft_run.py`](draft_run.py)** makes the copy of a run that holds the drafts.
- **[`spot_check.py`](spot_check.py)** draws the blind spot-check sheet and reports it;
  `spot_check_key.json` is its key, and `spot_check.json` the grades and agreement.
