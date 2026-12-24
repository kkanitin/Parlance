# Naturalness on general-domain Thai: the existing rewrite on en→th (PAR-233)

PAR-233 (epic PAR-230) runs PAR-221's `naturalize` rewrite and Thai pack, unchanged, on
general-domain Thai. PAR-221 found no naturalness gain on en→th, but it tested en→th on
statute text only. This run asks whether that was a result about Thai or about statutes.

> **Scope.**
> - **Set:** `fleurs-th-en` v0.1 (`data/public/th-fleurs-v0.1/`), the 75 en→th items of
>   the M subset: news, travel guides and a children's encyclopedia. The set is
>   **unreviewed**: references are FLoRes-101's professional translations, not checked by
>   us. They play no part in the naturalness result, which compares outputs with each
>   other. **No quality claim is made.**
> - **Likely seen in training.** FLoRes is a widely used public benchmark.
> - **The naturalness judge is an LLM** (Opus 5.5, `naturalness.v1`). On PAR-221's en→th
>   spot check it agreed with the project owner on 6 of 9 decided items (a self-review,
>   not an independent native review). It has not been checked against native Thai prose
>   (PAR-232).
> - **Added later (PAR-232): the judge is [not trusted for en→th](../2026-12-21-naturalness-judge-check-th/README.md).**
>   On 15 items of this run it chose the rewrite every time, and the owner 8 times (5 draft,
>   2 ties). Read the win rates below as this judge's preference, not as a measured gain.
> - **No critic.** L1 gates and COMET only (`eval-score --no-critic`), as for the other
>   unreviewed sets.
> - **The Thai pack is unreviewed** (`th.v1`, PAR-219).
> - **The statute comparison rows are PAR-221's,** on `oic-insurance-acts` v0.3, whose
>   references were **reviewed by an LLM, not a native speaker**.
> - **The meaning-change readings are Claude's, not a native speaker's.** The owner has
>   not checked them yet, so the "changes a fact" counts are provisional.

## Result

**On general Thai the rewrite makes en→th read clearly more native: 88.2 [82.4, 93.6]
against its own draft, where statute text showed no difference (55.7). So PAR-221's "no
gain on en→th" does not hold for Thai in general. It may come from the statute text, or
partly from the judge, which was told a different genre for each set ("insurance
legislation" against "informational prose"). With the Thai pack the rewrite also wins
(86.9 against its own draft), but the pack was not judged against the rewrite without it
here, so its effect on general text is not measured. The rewrite also changes meaning:
the judge flags 15 of 75 rewrites without the pack and 7 with it, against 1 and 0 of
their drafts. In Claude's reading (not a native speaker's), 4 and 2 of those change a fact
or an attribution, and no L1 gate catches them.**

| Done-when (PAR-233) | Result |
|---|---|
| Rewrite win rate, with and without the pack, for general en→th, with intervals and meaning-change flags | Without the pack **88.2 [82.4, 93.6]**, p < 0.001; with it **86.9 [81.1, 92.4]**, p < 0.001. Meaning flags: rewrite 15 / draft 1 without the pack, 7 / 0 with it. See [naturalness](#naturalness). |
| Whether "no gain on en→th" is a statute-only result | **Yes, by the rule set before the run** (an own-draft interval clear of 50 means the statute result was specific to the genre): both intervals are more than 30 points above 50. Statute text: 55.7 [46.0, 65.3] and 52.0 [42.3, 62.3]. The judge was given a different genre for each set, so part of the gap may be the judge's instruction, not the text. See [statute or Thai?](#statute-or-thai). |

## Setup

PAR-221's setup, run for its vi-v0.1 check (FLEURS, unreviewed, no critic):

1. **Baseline:** Sonnet 5.5 at temperature 0,
   `domain,glossary,register,context,memory,stable_prefix` on `translate.v3`
   (`PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`), the set's own draft glossary and memory,
   `--target-locale en-US`. `context` does nothing here, because FLEURS items have no
   `context_before`.
2. **+ general rewrite:** variant 1 + `naturalize` (`naturalize.v2`, no pack).
3. **+ general rewrite + Thai pack:** variant 2 + `language_pack` (`th.v1@0d23b6f9`).

**Items:** `test_set.m.jsonl --limit 75`. M lists its 75 en→th items first, so the limit
takes exactly those. th→en was left out to keep to the budget.

**Naturalness judge:** `eval-naturalness`, Opus 5.5, `naturalness.v1@f6c6b862`, 3 repeats
per item, order shuffled from seed 20261107, genre "informational prose (news, travel
guides, encyclopedia)". **Each rewrite is judged against its own draft**
(`TranslationResult.naturalize.draft`, through PAR-221's
[`draft_run.py`](../2026-12-20-naturalness-ablation-oic-v0.3/draft_run.py)), so only the
rewrite differs. Segments the rewrite left alone are identical, and the judge counts
identical texts as ties with no call.

**Decision rule, set before the run:** if the own-draft interval for en→th stays clear of
50, PAR-221's en→th result was specific to statutes. If it spans 50, it was not. The
judge's run-to-run noise on 50 items is about ±11 points (PAR-221's 3-vs-2 control).

## Naturalness

The rewrite's win rate against its own draft counts a tie as half. The interval is a 95%
bootstrap over items, and p tests against no preference (50). "Meaning %" is the share of
items where the judge said that side changed the meaning in at least half of its repeats.
The statute rows are PAR-221's, with the same judge model, prompt, seed and repeats, but a
different genre in the prompt: "insurance legislation" there, "informational prose (news,
travel guides, encyclopedia)" here.

| Genre | Variant | Items | Identical | Rewrite win rate | Interval | p | Ties % | First shown won % | Draft meaning % | Rewrite meaning % | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| general (FLEURS) | 2 + rewrite | 75 | 5 | **88.2** | [82.4, 93.6] | <0.001 | 10.2 | 48.0 | 1.3 | **20.0** | **rewrite reads more native** |
| general (FLEURS) | 3 + rewrite + pack | 75 | 9 | **86.9** | [81.1, 92.4] | <0.001 | 14.7 | 49.0 | 0.0 | 9.3 | **rewrite reads more native** |
| statute (PAR-221) | 2 + rewrite | 50 | 15 | 55.7 | [46.0, 65.3] | 0.293 | 38.0 | 41.9 | 4.0 | 8.0 | no difference |
| statute (PAR-221) | 3 + rewrite + pack | 50 | 13 | 52.0 | [42.3, 62.3] | 0.757 | 36.0 | 51.0 | 2.0 | 16.0 | no difference |

- **A large gain on general text.** The rewrite changed 70 of 75 items (variant 2) and the
  judge preferred it on most of them, with few ties (10%). On statute text it changed 35 of
  50 and the judge mostly called it even (38% ties).
- **The pack's effect is not measured here.** Each rewrite beats its own draft about
  equally (86.9 with the pack, 88.2 without), but the two variants were not judged against
  each other (budget). Their drafts differ, so the two rows are not a paired comparison,
  and both win rates are near the ceiling, where a real pack effect would barely move
  them. On statutes the direct comparison was run and showed no difference (51.7
  [39.3, 62.3], PAR-221).
- **Position bias is small:** the text shown first won 48–49% of the time.

### Statute or Thai?

The same rewrite gives a large gain on general Thai and none on statute Thai. So PAR-221's
en→th result does not hold for Thai in general. Three readings fit it, and this run cannot
tell them apart:

1. **Statute drafts leave little to fix.** A strong Thai statute draft is already close
   to native statute prose.
2. **The rewrite's idea of "natural" fits one genre.** Plainer wording and verbs over
   nouns suit news and travel prose, not statutes. The epic's notes on PAR-221's drafts
   point this way: the rewrite won where it reached a statute formula and lost where it
   went plain.
3. **The judge's instruction differs.** `naturalness.v1` asks the judge how natively each
   text reads "to a fluent Thai reader of this genre" and to mark down "word choice that does
   not fit the genre". It was told "insurance legislation" for the statute set and
   "informational prose" here. A judge told "legislation" may mark down plain rewrites it
   would prefer under "informational prose", so part of 55.7 against 88.2 may be the
   instruction, not the text.

Measuring the gap to native text per genre (PAR-231) can separate the first two. Judging
one set under both genre instructions would test the third.

Two more caveats limit the comparison. The sets differ in more than genre (sentence
length, a glossary of 22 terms against the statute glossary, FLoRes sentences probably
seen in training). And the judge has been checked against a native reader only on 9
statute items.

## Meaning changes

Items where the judge said the rewrite changed the meaning, in at least half of its
repeats. Every flagged item was read by hand **by Claude (an LLM), not by a native
speaker**, comparing the source, the draft and the rewrite. The owner has not checked
these readings.

| Variant | Judged | Draft flagged | Rewrite flagged | Changes a fact or attribution | Shifts emphasis or adds or drops a word | No real change |
|---|---|---|---|---|---|---|
| 2 + rewrite | 75 | 1 | **15** | **4** | 9 | 2 |
| 3 + rewrite + pack | 75 | 0 | **7** | **2** | 4 | 1 |

The changes to a fact or an attribution:

| Item | Variant | What the rewrite changed |
|---|---|---|
| `fleurs-test-s1759-en-th` | 2 | "apparently heavily medicated" → "appears to have been **drugged** heavily" (ถูกวางยา: by someone else) |
| `fleurs-test-s1759-en-th` | 3 | the same phrase → "appears to have been **injected** with drugs until heavily dazed" (ถูกฉีดยา) |
| `fleurs-test-s1862-en-th` | 2 | "a system the FAA **claims** would allow…" → "the FAA **states**" (ระบุว่า): the source's doubt is gone |
| `fleurs-test-s1941-en-th` | 2 | "make an adoption plan for their baby" → "plan to **take their baby as their adopted child**": it reads as the couple adopting, not placing the baby for adoption |
| `fleurs-test-s1991-en-th` | 2 | "the Church, which had become rich and powerful, came under scrutiny" → "became very rich and powerful, **and so** was scrutinized": a cause the source does not state |
| `fleurs-test-s1799-en-th` | 3 | the name Carpanedo, คาร์ปาเนโด in the draft → คาร์ปาเนโ (the final ด dropped: "คาร์ปาเนโยังลงแข่ง") |

The smaller shifts drop a hedge ("is considered" → "is", s1707), a discourse marker
("First,", s1866; "also", s1738), or add a word the source does not have ("more
conveniently", s1821; "clearly", s1908; "on the walls", s1870). "most successful" became
"most capable" (s1939), and "the main focus" became "an important spot" (s1742).

- **No clear ranking of the genres by meaning changes.** Without the pack, general text
  has more flagged rewrites than statutes: 15 of 75 (20%) against 4 of 50 (8%). With the
  pack it has fewer: 7 of 75 (9%) against 8 of 50 (16%). The drafts differ between
  variants and sets, and the samples are small, so neither genre can be called riskier.
  The rewrite does rewrite more here (70 of 75 items against 35 of 50).
- **No L1 gate caught any of them.** The gates check numbers, identifiers, negation,
  length, format and glossary terms. A changed verb, a lost hedge or a misspelt name keeps
  all of those. This is PAR-221's main finding again, on a second genre: a source-aware
  meaning check (PAR-237) is needed before the rewrite can be trusted.
- **Variant 3 flags fewer items (7 against 15).** Its drafts differ from variant 2's, and
  the two were not judged against each other, so this does not show that the pack makes
  the rewrite safer.

## Accuracy where the gates look

| Variant | L1 failed | Adherence | Consistency | COMET | chrF |
|---|---|---|---|---|---|
| 1 baseline | 1 | 100.0 | 100.0 | 89.6 | 56.8 |
| 2 + rewrite | 2 | 100.0 | 100.0 | 87.8 | 51.3 |
| 3 + rewrite + pack | 2 | 100.0 | 100.0 | 88.3 | 51.6 |

Paired differences, B minus A, 95% bootstrap interval:

| Comparison | COMET | chrF | L1 failure rate |
|---|---|---|---|
| 2 − 1 | −1.79 [−3.32, −0.74], p < 0.001 (below the 3-point noise threshold) | **−5.5** [−7.4, −3.7], p < 0.001 | +1.3 [0.0, +4.0] |
| 3 − 2 | +0.48 [−0.08, +1.06] | +0.3 [−1.0, +1.6] | 0.0 |

- **The one new L1 failure is a gate false positive, and it is in the draft.**
  `fleurs-test-s1947-en-th` fails the facts gate in variants 2 and 3 because "since the
  1800s" became "since the 19th century" (คริสต์ศตวรรษที่ 19), and the gate looks for
  "1800". The meaning is the same, and both variants' drafts already had that wording: the
  rewrite did not cause it. Variant 1's translation kept "1800" (คริสต์ทศวรรษ 1800).
  `fleurs-test-s1872-en-th` fails facts in all three variants.
- **The rewrite moves the text away from the reference.** chrF falls 5.5 points
  (significant, past the noise threshold). COMET falls 1.8: p < 0.001, but below
  `eval-compare`'s 3-point noise threshold, so `eval-compare` calls it noise. On statutes
  the falls were 0.4 chrF and 0.1 COMET. Part of this is
  expected: the rewrite rewords freely, and the references are one translator's wording.
  The meaning changes above show that part of it is not.
- **Terminology holds:** adherence and consistency stay at 100 (17 items carry glossary
  terms).

## Pattern rate

The Thai pack's regex patterns, hits per 1,000 English-side words, on each rewrite and its
own draft. General text is where the pack's patterns should occur.

| Genre | Variant | Items | English words | Draft | Rewrite | Draft hits | Rewrite hits |
|---|---|---|---|---|---|---|---|
| general | 2 + rewrite | 75 | 1672 | 6.6 (11) | 4.2 (7) | passive ถูก 6, Western punctuation 3, nominal chain 2 | passive ถูก 5, nominal chain 1, Western punctuation 1 |
| general | 3 + rewrite + pack | 75 | 1672 | 4.2 (7) | 3.0 (5) | passive ถูก 4, Western punctuation 2, nominal chain 1 | passive ถูก 2, nominal chain 2, Western punctuation 1 |
| statute | 2 + rewrite | 50 | 2565 | 2.7 (7) | 2.7 (7) | passive ถูก 6, nominal chain 1 | the same |
| statute | 3 + rewrite + pack | 50 | 2565 | 2.3 (6) | 2.3 (6) | passive ถูก 6 | passive ถูก 5, padding verb 1 |

- **The patterns do occur more on general text** (4.2–6.6 per 1,000 words in the drafts,
  against 2.3–2.7 on statutes), and the rewrite lowers them here, where on statutes it left
  them as they were.
- **Still too few to mean much:** 5 to 11 hits on 75 items. Most are the passive ถูก, and
  three of the seven patterns never fire. The pack with the rewrite ends lowest (3.0), but
  its draft also started lower (4.2 against 6.6), so the rewrite removed no more hits with
  the pack than without it (2 against 4). The pack is not shown to add to the
  rewrite on this measure either.

## Rewrite acceptance, speed and cost

| Genre | Variant | Segments | Rewritten | Accepted | Rejected (reasons) | Segment ms p50 | Calls / segment | Output tokens / segment | USD / 1k segments |
|---|---|---|---|---|---|---|---|---|---|
| general | 1 baseline | 85 | – | – | – | 1656 | 0.88 | 118 | 1.90 |
| general | 2 + rewrite | 85 | 83 | 78 (94%) | 5 (negation 4, length 1) | 3348 | 1.76 | 233 | 4.07 |
| general | 3 + rewrite + pack | 85 | 78 | 72 (92%) | 6 (negation 4, length 1, terms 1) | 3317 | 1.76 | 253 | 3.82 |
| statute | 1 baseline | 88 | – | – | – | 1229 | 0.57 | 162 | 2.93 |
| statute | 2 + rewrite | 88 | 53 | 50 (94%) | 3 (negation 2, facts 1, identifiers 1) | 2509 | 1.14 | 307 | 5.15 |
| statute | 3 + rewrite + pack | 88 | 56 | 53 (95%) | 3 (negation 2, facts 1, identifiers 1) | 2649 | 1.14 | 296 | 4.67 |

- **The rewrite rewrites almost every general segment** (83 of 85, against 53 of 88 on
  statutes), and the guard keeps 92–94%.
- **Cost, as on statutes:** twice the calls, twice the time per segment (+1.7 s) and about
  $2.2 more per 1,000 segments. Here that buys a win rate of 88.

## Cost

| Step | Cost (USD) |
|---|---|
| Translation: 3 variants × 75 en→th items | 0.83 |
| Naturalness judge: 2 + rewrite and 3 + rewrite + pack against their drafts | 3.19 |
| **Total** | **about 4.0** |

## Reproduce

```bash
B=domain,glossary,register,context,memory,stable_prefix
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run --extra comet parlance eval \
  --set data/public/th-fleurs-v0.1/test_set.m.jsonl --limit 75 \
  --features $B --features $B,naturalize --features $B,naturalize,language_pack \
  --glossary-csv data/public/th-fleurs-v0.1/glossary.csv \
  --memory-file data/public/th-fleurs-v0.1/translation_memory.csv \
  --target-locale en-US --concurrency 8 --comet                      # 20261220T134934Z
R=runs/20261220T134934Z
uv run --extra comet parlance eval-score $R --no-critic \
  --glossary-csv data/public/th-fleurs-v0.1/glossary.csv
uv run python docs/results/2026-12-20-naturalness-ablation-oic-v0.3/draft_run.py $R
# V2, V3: llm[domain+glossary+register+context+memory+naturalize(+language_pack)+stable_prefix]
uv run parlance eval-naturalness $R --against $R-drafts --variant "$V2" \
  --genre "informational prose (news, travel guides, encyclopedia)" --concurrency 4
uv run parlance eval-naturalness $R --against $R-drafts --variant "$V3" \
  --genre "informational prose (news, travel guides, encyclopedia)" --concurrency 4
uv run parlance eval-compare <set folder> <set folder> --variant-a "$V1" --variant-b "$V2" \
  --out <set folder>/compare-2v1.json                                # and 3v2
uv run python docs/results/2026-12-20-naturalness-general-th-fleurs-v0.1/report_tables.py
```

Git `d3d20c2` plus this folder's script. No rate-limit retries and no translation errors.

## Files

- **`th-fleurs-v0.1/`**: the run's `manifest.json`, `summary.md`, `comparisons.json`,
  `scorecard.json`, `scorecards.jsonl`, `speed.json`, `compare-2v1.json`,
  `compare-3v2.json` and `naturalness/` (the judge's reports and per-item counts, and the
  pattern rates in `patterns/`). The naturalness files are renamed `<B>-vs-draft`:
  `eval-naturalness`'s own names make the path too long for Windows. Ids and numbers
  only. The outputs stay in the git-ignored run folder.
- **[`report_tables.py`](report_tables.py)** builds the tables above from those files and
  PAR-221's statute files, offline, and writes [`tables.json`](tables.json). The
  meaning-change readings and the chrF row come from reading the run by hand and from
  `summary.md`.
