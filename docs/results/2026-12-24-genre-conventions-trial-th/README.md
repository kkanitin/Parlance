# Genre conventions: in the translate prompt or in the rewrite, en→th (PAR-235)

PAR-235 (epic PAR-230). The Thai pack has genre entries: set phrases and native excerpts for
legislation, and native excerpts for general prose (`th.v3`, **self-reviewed** by the project
owner, not independently). This trial asks where they make en→th read more native: in the
translate prompt (**A**, `genre_conventions`), in the naturalize rewrite (**B**,
`genre_rewrite`), or in both (**A+B**).

> **Status: decision rule and method fixed, not run yet.** The rule was committed before any
> paid call.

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
