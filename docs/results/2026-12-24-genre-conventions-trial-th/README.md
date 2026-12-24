# Genre conventions: in the translate prompt or in the rewrite, en→th (PAR-235)

PAR-235 (epic PAR-230). The Thai pack has genre entries: set phrases and native excerpts for
legislation, and native excerpts for general prose (`th.v3`, **self-reviewed** by the project
owner, not independently). This trial asks where they make en→th read more native: in the
translate prompt (**A**, `genre_conventions`), in the naturalize rewrite (**B**,
`genre_rewrite`), or in both (**A+B**).

**B, the rewrite, is chosen: it is the only variant that passes the rule fixed before the run.
The evidence is thin.** The owner ranked it above the baseline in 60.4% of the items (ties
half), 9 better and 4 worse, with 11 items it left unchanged; the 95% interval is [45.8, 75.0].
**A, the translate prompt, does not gain:** the owner preferred the baseline to it, 16 to 8.
Adding A to B did not help either.

| | A, translate prompt | B, rewrite | A+B |
|---|---|---|---|
| Owner's ranking vs baseline, 24 items | 33.3 [16.7, 54.2] | **60.4** [45.8, 75.0] | 41.7 [20.8, 62.5] |
| Judge vs baseline, statute (50) | 60.3 [50.0, 70.7] | 54.3 [49.3, 59.7] | **64.0** [54.3, 74.0] |
| Judge vs baseline, general (48) | **66.7** [53.8, 78.1] | **83.7** [76.0, 90.3] | **80.9** [70.8, 89.6] |
| New L1 failures | 1 | 0 | 1 |
| L2 adherence, statute (baseline 99.2) | 100.0 | 99.2 | 100.0 |
| Judge's meaning flags, variant / baseline | 19 / 10 | 0 / 0 | 17 / 9 |
| **Gains and is safe** | **no** | **yes** | **no** |

Bold judge figures are clear of 50 with p < 0.05.

> **Read this with it.**
> - **The ranking is the project owner's self-review,** blind, by a native Thai speaker who
>   built the pipeline and reviewed the pack. It is not an independent review.
> - **This does not show that the conventions themselves help.** There was no arm with the
>   rewrite and no conventions, and PAR-233 found the plain rewrite winning on general Thai
>   with the same judge. PAR-239's ablation has to separate the two.
> - **The statute references are LLM-reviewed and the general set is unreviewed.**

## Decision rule

Fixed on 2026-12-24, before any output existed, and coded in `trial.py` (`decide`). The
naturalness judge is [not trusted for en→th](../2026-12-21-naturalness-judge-check-th/README.md)
(PAR-232), so it cannot choose alone: the owner's blind ranking has to agree.

1. **A variant gains** if the owner ranks it above the baseline in more than 55% of the items
   (pooled over both genres, a tie counting half; PAR-232's lean band) **and** the judge's
   verdict against the baseline is for it in at least one genre and against it in neither. A
   verdict is `eval-naturalness`'s own: the interval is clear of 50 and p < 0.05.
2. **It is safe** if it has no L1 failure the baseline does not have (each one is read, and a
   gate false positive is named and not counted), no drop in L2 adherence whose paired
   interval is below 0, and no rise in the judge's meaning-change flags against the baseline's
   whose paired interval is above 0.
3. **Among variants that gain and are safe, the cheapest is chosen,** unless a dearer one
   beats it: above 55 in the owner's ranking of the two, and a paired interval above 0 on the
   judge's scores.
4. **If none gains safely, neither place is chosen,** and this page says so.

Results are shown per genre, but the rule is pooled: 12 items per genre are too few to choose
a different place for each.

## Method

**Four variants**, translated in one run per genre with Sonnet 5.5 at temperature 0 on
`translate.v3`:

| Variant | Added features |
|---|---|
| Baseline | none |
| A | `genre_conventions` |
| B | `naturalize,genre_rewrite`, with the guard and the meaning check on Opus 5.5 (PAR-237) |
| A+B | all three |

`locale_formatting` (PAR-236) is on in **all four**, so digits and list endings are the same by
rule and cannot decide a comparison. The prompts do not mention them.

| Genre | Items (en→th) | Features in every variant |
|---|---|---|
| Statute | 50, the en→th half of `oic-insurance-acts` v0.3's tuning set (references **reviewed by an LLM, not a native speaker**) | `domain,glossary,register,context,memory,stable_prefix,locale_formatting` |
| General | 48, `th-native-general` v0.1's return leg (**unreviewed**; its English is Parlance's own machine translation, PAR-231) | `register,context,stable_prefix,locale_formatting` |

**The conventions are the same text in A and B:** every set phrase and every excerpt of the
genre's entry. The ticket asks for excerpts "similar to each draft"; with three per genre there
is nothing to select from. General prose has **no set phrases**, so there the trial tests
excerpts only, and B keeps the general list of signs of translation.

**Shared drafts.** Two drafts from the same prompt differ even at temperature 0, so comparing
variants that each made their own draft mixes that noise with the effect. B's own draft is made
by the baseline's prompt and A+B's own draft by A's, so those drafts serve as the baseline's
and A's text (`trial.py paired`): B against the baseline, and A+B against A, differ only by the
rewrite. A against the baseline still compares two drafts, because A acts on the draft. Cost
and time come from each variant's own calls. *This paragraph was added after a smoke test on 2
items per genre showed the noise, and before the full run; the decision rule did not change.*

**Naturalness judge:** `eval-naturalness`, Opus 5.5, `naturalness.v1`, seed 20261107, genres
"insurance legislation" and "encyclopedia article", as in PAR-231. Three repeats against the
baseline, one against the native text (the gap to native is context, not part of the rule).

**The owner's sheet:** `trial.py sheet` draws 12 items per genre (seed 20261224) from the items
where A or B changed the baseline's text, and shows the source and the four outputs in random
order; equal outputs are shown once. The owner ranks them, ties allowed, and can mark a text's
meaning as wrong. The owner sees no judge result before the ranks are in. This is a
**self-review** by the person who built the pipeline and reviewed the pack.

## Result

Run on 2026-12-24: `translate.v3@8e3ebf8f`, `genre_conventions.v1@63444021`,
`naturalize.v3@1161350c`, pack `th.v3@76f94f65`, code `75a8a75` (the manifests say `-dirty`
because documentation was being edited; `src/` was unchanged). No translation failed. Total
cost about $16.45: $3.60 for translation, smoke test included, and $12.83 for the judge.

### The owner's ranking

How often the first variant was ranked above the second, a tie counting half, in %, with a 95%
bootstrap interval over items:

| Comparison | Pooled (24) | Statute (12) | General (12) | Better / tie / worse |
|---|---|---|---|---|
| A vs baseline | 33.3 [16.7, 54.2] | 41.7 | 25.0 | 8 / 0 / 16 |
| B vs baseline | 60.4 [45.8, 75.0] | 62.5 | 58.3 | 9 / 11 / 4 |
| A+B vs baseline | 41.7 [20.8, 62.5] | 41.7 | 41.7 | 10 / 0 / 14 |
| B vs A | 66.7 [45.8, 83.3] | 58.3 | 75.0 | 16 / 0 / 8 |
| A+B vs A | 52.1 [39.6, 64.6] | 54.2 | 50.0 | 6 / 13 / 5 |
| A+B vs B | 37.5 [20.8, 58.3] | 41.7 | 33.3 | 9 / 0 / 15 |

- **All 11 ties of B are identical texts:** the rewrite kept the draft (9 statute, 2 general).
  Where it changed something the owner preferred it 9 times of 13, which chance alone gives
  often (two-sided sign test, p = 0.27).
- **On statute text B rarely acts.** The model rewrote 15 of 88 segments and 12 were kept. The
  owner preferred all 3 changed statute items on the sheet; three items prove little.
- **Wrong meaning** was ticked on two items: on the baseline and B in one, on A and A+B in the
  other. Each time the draft was already wrong and its rewrite kept the error.

### The judge against the owner

On the sheet's items that both decided, they chose the same side in 10 of 23 for A, 8 of 13
for B and 7 of 22 for A+B. **On its own the judge would have counted all three variants as
gains,** two of which the owner ranked below the baseline. PAR-232 warned of this.

Against the native text (one repeat, context only), no variant comes close to 50:

| Genre | Baseline | A | B | A+B |
|---|---|---|---|---|
| Statute | 19.0 [10.0, 28.0] | 28.0 [17.0, 40.0] | 24.0 [14.0, 35.0] | 22.0 [13.0, 32.0] |
| General | 22.9 [12.5, 35.4] | 33.3 [20.8, 47.9] | 35.4 [22.9, 50.0] | 39.6 [25.0, 54.2] |

### Accuracy

I (Claude, an LLM) read the L1 failures and the new statute meaning flags; the readings are in
[`readings.json`](readings.json) and are **not a native speaker's**. The new flags on general
text were not classified one by one.

- **A's new L1 failure is real, but probably not A's doing.** In `life-act-s122` section 118
  came out as a mangled number with a broken character. The model does this now and then when
  it writes Thai digits itself: 2 of 100 statute drafts from the baseline's prompt had one, and
  3 of 100 from A's. The digit rule (`locale_formatting`) did not cause it, and the `facts` and
  `identifiers` gates catch it. A fails the rule without it.
- **A set phrase can add meaning.** In `life-act-s66.1` A wrote "โดยอนุโลม" (mutatis mutandis)
  where the source says only that the provisions "shall apply", although the prompt forbids
  using a phrase for something the source does not say.
- **B raised no meaning flag,** with the meaning check on. The check refused 37 of the 133
  general rewrites, 24 of them for moving content between segments.

### Cost and time

Each variant's own calls, from [`effort.json`](statute/effort.json):

| Genre | Variant | USD per 1,000 segments | ms per segment |
|---|---|---|---|
| Statute | Baseline | 2.99 | 1,330 |
| Statute | A | 2.34 | 1,317 |
| Statute | B | 4.95 | 2,430 |
| Statute | A+B | 4.49 | 2,555 |
| General | Baseline | 1.40 | 1,007 |
| General | A | 1.29 | 1,044 |
| General | B | 4.99 | 2,737 |
| General | A+B | 4.96 | 2,860 |

B costs 1.7 times the baseline on statute text and 3.6 times on general text, and takes 1.8
and 2.7 times as long. A's prompt is longer yet no dearer here. I did not look into why;
prompt caching and the order the variants ran in may play a part.

## What follows

- **`genre_rewrite` is the approach to carry into PAR-239,** which must include a plain
  `naturalize` arm to show whether the conventions add anything to the rewrite.
- **`genre_conventions` is not recommended.** It stays available so this run can be repeated.
- **Both flags are off by default and in no mode.** Without them prompts, template ids and
  results are as before (`tests/unit/test_genre_conventions.py`).

## Limits

- **24 items catch only a clear difference,** and 12 per genre are too few to choose per genre.
- **The judge is not trusted for en→th,** so its half of the rule is weak support.
- **The legislation entry comes from the Non-Life Insurance Act,** a sibling of the tested Life
  Insurance Act. A statute result may not carry over to other laws.
- **General text tested excerpts only,** because that entry has no set phrases.
- **`translate.v3` asks for a "legal drafter's" phrasing even on general text.** It is the same
  in all four variants, but it may hold the baseline and A back there.

## Reproduce

The run folders hold text and are git-ignored; the tables rebuild offline from this folder:

```bash
uv run python docs/results/2026-12-24-genre-conventions-trial-th/trial.py report
```

The translation runs, with `PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3` (statute; general in the
[table above](#method) with `--genre general_prose` and `--glossary-csv data/glossary.csv`):

```bash
F=domain,glossary,register,context,memory,stable_prefix,locale_formatting
uv run parlance eval --set data/public/v0.3/test_set.tuning.jsonl --limit 50 \
  --genre legislation --target-locale en-US --concurrency 8 \
  --glossary-csv data/public/v0.3/glossary.csv \
  --memory-file data/public/v0.3/translation_memory.csv \
  --features $F --features $F,genre_conventions \
  --features $F,naturalize,genre_rewrite \
  --features $F,genre_conventions,naturalize,genre_rewrite
```
