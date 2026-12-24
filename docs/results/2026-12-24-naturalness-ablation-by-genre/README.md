# The naturalize steps on Thai by genre, a generality check, and the go/no-go (PAR-239)

PAR-239 closes epic PAR-230. It adds the epic's pieces one at a time to the baseline, on en→th
statute and general text, and decides what is on by default for each genre.

**Outcome: locale formatting goes on by default when a request names a genre. The rewrite stays
opt-in for both genres.** The owner's blind ranking does not show that it reads better, although
the judge says it does ([ADR 0016](../../adr/0016-genre-defaults.md)).

*The rule and the method below were committed before the runs (`9273db7`) and have not been
changed since. The results follow them.*

## Decision rule

Fixed on 2026-12-24, before any output of this run existed, and coded in `ablation.py`
(`decide`). The naturalness judge is
[not trusted for en→th](../2026-12-21-naturalness-judge-check-th/README.md) (PAR-232), so it
cannot decide alone: the owner's blind ranking has to agree.

**The rewrite** (`naturalize,genre_rewrite`, with the meaning check) is on by default for a
genre if all of these hold:

1. **The owner prefers it.** Against the baseline, the owner's pooled rate (a tie counts half)
   has a 95% interval above 50, and the genre's own rate is above 55.
2. **The judge is not against it:** its verdict on the final output against the baseline is not
   for the baseline in that genre.
3. **It is safe,** by PAR-235's rule: no L1 failure the baseline does not have (each one is
   read; a gate false positive is named and not counted), no drop in L2 adherence whose paired
   interval is below 0, no rise in the judge's meaning flags whose paired interval is above 0.
   On statute the L1 and L2 checks also cover the 50 unseen items.
4. **The plain rewrite is not better:** the owner does not rank the rewrite without genre data
   above the final output in more than 55% of the items. If it is, neither is on by default,
   because the sheet is drawn from items the *final* output changed and so cannot test the
   plain rewrite fairly.

Otherwise it stays opt-in.

**Locale formatting** is a rule on the output with no model call, so it is decided on its own.
It is on by default for a genre if at least 90% of the native texts that hold a number write
it only in the genre's digits, and it causes no L1 failure that the unformatted text lacks.

**Genre data:** the sheet also answers PAR-235's open question. The data is said to add
something only if the owner's pooled rate for the final output against the plain rewrite has an
interval above 50.

## Method

**Five steps,** each added to the one before, with Sonnet 5.5 at temperature 0 on
`translate.v3`:

| Step | Added |
|---|---|
| Baseline | PAR-198's tuned configuration, as in PAR-221 and PAR-235 |
| + rewrite, no language data | `naturalize` |
| + Thai genre data | `genre_rewrite` |
| + locale formatting | `locale_formatting` |
| + meaning check | the check on Opus 5.5 (PAR-237); this is the final output |

- **One shared draft.** All steps start from the same draft (`eval --share-answers`), so a
  difference is the step's own and not draft noise.
- **Steps without the meaning check are measured, never shipped.** The pipeline does not keep a
  rewrite unchecked; it records the text as it would be (`NaturalizeReport.unchecked`).
- **th→en has three different steps,** because English has no genre data: the baseline, the
  rewrite, and the rewrite with the check.

| Set | Items | Review status |
|---|---|---|
| Statute: `oic-insurance-acts` v0.3 tuning set | 50 en→th, 50 th→en | references **reviewed by an LLM, not a native speaker** |
| General: `th-native-general` v0.1, return leg | 48 en→th | **unreviewed**; its English is Parlance's own machine translation |
| Unseen statute: drawn from v0.3, no item or text shared with M or the held-out set (`extra_items.json`) | 50 en→th | as the statute set; used for the owner's sheet, L1 and L2 only |
| Japanese: `jlt-insurance-acts` v0.1, S | 26 en→ja, 24 ja→en | **unreviewed** |
| Vietnamese: `fleurs-vi-en` v0.1, S | 25 en→vi, 25 vi→en | **unreviewed** |

The held-out set is not used. The Thai pack is `th.v3`, **self-reviewed** by the project owner.

**Judge:** `eval-naturalness`, Opus 5.5, `naturalness.v1`, seed 20261107, the genre names of
PAR-221 and PAR-231. Three repeats against the baseline; one against native text, for context.

**Generality:** Japanese and Vietnamese run the rewrite with the check and no language data,
against its own draft. Only the direction and critical errors are reported.

**The owner's sheet:** 15 items per genre (seed 20261225), from the en→th items whose final
output differs from the baseline, leaving out PAR-235's 24. It shows the source and three
texts in random order: the baseline, the plain rewrite and the final output. All three get the
genre's digits and list endings, so formatting cannot give a text away, and both rewrites have
the meaning check. The owner ranks them without seeing any judge result. This is a
**self-review** by a native Thai speaker who built the pipeline and reviewed the pack.

## Results

The runs had no errors, and every variant's draft was the baseline's. They cost **$21.43**:
$6.03 for translation, $0.15 for a smoke test and $15.25 for the judge.

### The decision

| Condition for the rewrite | Statute | General |
|---|---|---|
| 1. Owner, pooled interval above 50 | **no** (53.3 [36.7, 70.0]) | **no** (the same rate) |
| 1. Owner, the genre's own rate above 55 | yes (60.0) | **no** (46.7) |
| 2. Judge not for the baseline | yes | yes |
| 3. Safe | yes | yes |
| 4. Plain rewrite not better | yes | yes |
| **On by default** | **no** | **no** |

| Condition for locale formatting | Statute | General |
|---|---|---|
| Native texts that use only the genre's digits (at least 90%) | 100% | 100% |
| L1 failures the unformatted text lacks | 0 | 0 |
| **On by default** | **yes** | **yes** (it changed no text here) |

### The owner's ranking, en→th (self-review)

Rates count a tie as half. "Final" is the rewrite with Thai genre data and the meaning check.

| Comparison | Statute (15) | General (15) | Pooled (30) | Better / tie / worse |
|---|---|---|---|---|
| Final vs baseline | 60.0 [33.3, 86.7] | 46.7 [20.0, 73.3] | 53.3 [36.7, 70.0] | 16 / 0 / 14 |
| Plain rewrite vs baseline | 60.0 [36.7, 83.3] | 36.7 [16.7, 60.0] | 48.3 [31.7, 65.0] | 12 / 5 / 13 |
| Final vs plain rewrite | 50.0 [26.7, 73.3] | 53.3 [26.7, 80.0] | 51.7 [35.0, 68.3] | 14 / 3 / 13 |

- **The rewrite is not shown to read better.** The owner preferred it in 16 of 30 items. With 30
  items only a large difference would show, so this does not prove the two are equal.
- **Genre data is not shown to add anything** to the plain rewrite. This was PAR-235's open
  question; its 60.4 for the same approach was not repeated here.
- The owner marked no text as having a wrong meaning.

### The judge, en→th (not trusted for this direction)

Win rate against the baseline. Flags are the items with a meaning flag, variant / baseline.

| Step | Statute | Flags | General | Flags |
|---|---|---|---|---|
| + rewrite, no language data | 59.3 [50.7, 68.0] | 4 / 0 | 84.7 [75.0, 93.1] | 13 / 1 |
| + Thai genre data | 63.7 [57.0, 70.7] | 2 / 0 | 93.1 [86.8, 97.6] | 7 / 1 |
| + locale formatting | 73.3 [65.7, 81.0] | 2 / 1 | no text changed | – |
| + meaning check (final) | 74.0 [67.0, 81.0] | 1 / 1 | 81.6 [75.3, 88.2] | 2 / 3 |
| Genre data vs plain rewrite | 50.3 [40.0, 60.3] | 2 / 4 | 51.4 [38.2, 64.2] | 9 / 11 |
| Baseline vs native text | 12.0 [4.0, 20.0] | 5 / 11 | 18.8 [8.3, 29.2] | 10 / 15 |
| Final vs native text | 25.0 [15.0, 37.0] | 5 / 7 | 35.4 [22.9, 50.0] | 13 / 14 |

- **The judge over-credits rewrites again.** On the sheet's 15 general items it chose the rewrite
  every time and the owner chose it 7 times. PAR-232 found 15 against 8.
- **The meaning check does its job.** On general text it cut the flagged items from 7 to 2, for a
  lower win rate (93.1 to 81.6).
- By this judge, both outputs still read as less native than native text.

### Accuracy

No step of any set has an L1 failure that its baseline lacks, and term adherence does not
change. The failures the baseline already has (general 3, en→ja 3, ja→en, en→vi and vi→en 1
each) remain in every step. The general set has no glossary terms to score.

| Final vs baseline | L1 new | L2 | Δ COMET | Δ chrF |
|---|---|---|---|---|
| Statute en→th | 0 | 100.0 → 100.0 | +1.19 [+0.70, +1.76] | +0.8 [+0.4, +1.4]* |
| Unseen statute en→th | 0 | 97.3 → 97.3 | +1.06 [+0.62, +1.56] | +0.5 [−0.2, +1.1] |
| General en→th | 0 | – | −0.37 [−1.48, +1.07] | −1.4 [−2.5, −0.6]* |
| Statute th→en | 0 | 98.8 → 98.8 | −0.68 [−1.20, −0.26] | −3.0 [−4.7, −1.7]* |

\* significant. The statute gain comes from formatting, not from the rewrite: the rewrite alone
changes COMET by −0.02 and chrF by −0.9*. Every step is in `tables.json`.

### What is switched on: formatting with no rewrite

The steps only have formatting on top of the rewrite, so the setting that ships was scored
separately, from the same runs and with no new model calls. **This check was added after the
decision and is not part of the rule.** Formatting changed 21 of 50 texts in each statute set and
0 of 48 general ones.

| Statute en→th | L1 failures | L2 | Δ COMET | Δ chrF | Native digits only |
|---|---|---|---|---|---|
| Tuning set | 0 | 100.0, unchanged | +1.06 [+0.59, +1.61] | +0.7 [+0.3, +1.2]* | 58% → 100% |
| Unseen items | 0 | 97.3, unchanged | +1.01 [+0.59, +1.49] | +0.7 [+0.3, +1.2]* | 60% → 100% |

### th→en

The final rewrite does not regress on L1, L2 or meaning flags (3 / 1). The judge prefers it, 71.0
[62.3, 79.7], but COMET and chrF fall. No person has graded this direction here, and the default
does not touch it: English has no genre entry.

### Generality: Japanese and Vietnamese, no language data

Direction and critical errors only. Both sets are unreviewed, the judge is not calibrated for
these directions, and **no quality claim is made**.

| Pair | Judge's direction | New L1 failures | Flags, variant / baseline |
|---|---|---|---|
| en→ja | none (53.2 [44.2, 61.5]) | 0 | 0 / 0 |
| ja→en | towards the rewrite, not significant (p 0.07) | 0 | 0 / 0 |
| en→vi | towards the rewrite | 0 | 2 / 1 |
| vi→en | towards the rewrite | 0 | 1 / 0 |

The rewrite runs on languages with no data and causes no critical error that the gates see.

### The meaning flags in the final outputs, read

The nine flagged outputs were read by **Claude, not a native speaker**.

- **Four come from the draft,** not the rewrite: all three en→th ones
  (`life-act-s87.2-i03-en-th`, `th-wikipedia-siam-square-p3-back`,
  `th-wikipedia-phetphra-uma-p1-back`) and `life-act-s86.2-i06-th-en`.
- **Four are small changes the rewrite made and the meaning check let through:** a dropped "with
  any person" (`life-act-s18-th-en`), an added "famous for" (`fleurs-test-s1663-en-vi`), a dropped
  "mixture" (`fleurs-test-s1833-en-vi`) and an added "other" (`fleurs-test-s1921-vi-en`).
- **One reads as the same meaning** (`life-act-s83.6-th-en`).

So the check reduces meaning changes but does not remove them all.

### Cost and time

| Baseline → final | USD per 1,000 segments | Milliseconds per segment |
|---|---|---|
| Statute en→th | 2.94 → 5.22 | 1,273 → 2,959 |
| General en→th | 1.38 → 5.19 | 1,027 → 2,917 |
| Statute th→en | 1.42 → 4.64 | 791 → 2,531 |
| en→ja / ja→en | 2.58 → 5.61 / 1.79 → 5.03 | 1,263 → 3,437 / 1,155 → 3,954 |
| en→vi / vi→en | 1.81 → 8.14 / 1.07 → 4.67 | 1,571 → 4,922 / 817 → 2,906 |

Formatting costs nothing: it is a rule. The times undo the shared answers and include the
meaning check in every rewrite step, so the check's own time cannot be read from them.

**Do not read `avg_latency_ms` in the `manifest.json` files.** Those numbers count a shared answer
as taking no time, so a step with more calls can look faster. Parlance now leaves them out for
runs with `share_answers`.

## Limits

- One grader, who built the pipeline and reviewed the Thai pack, on 30 items.
- The sheet holds only items the final output changed, so it says how good a rewrite is, not how
  much a whole document gains.
- No reference here was reviewed by a native speaker, and the general set's English is Parlance's
  own machine translation.

## Files

`ablation.py` makes everything from the runs. `ranks.json` holds the owner's ranks by variant,
`sheet_key.json` the letters, `tables.json` every table and the decision. Each set's folder has its
manifest, scorecards, comparisons, judge verdicts, cost and formatting counts. No file holds
source or output text.
