# The naturalize steps on Thai by genre, a generality check, and the go/no-go (PAR-239)

PAR-239 closes epic PAR-230. It adds the epic's pieces one at a time to the baseline, on en→th
statute and general text, and decides what is on by default for each genre.

*Results are added below once the runs are done. This first version fixes the rule and the
method.*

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
