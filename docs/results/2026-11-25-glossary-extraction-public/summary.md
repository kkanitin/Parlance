# Glossary candidate extraction on the public datasets (PAR-70)

How much of a known glossary `parlance glossary extract` recovers from a dataset's own
aligned pairs, and how much of its output is usable. Statistical extractor only (PAR-68),
default options (`min_count` 3, up to 5 tokens). Offline and deterministic: no model call.

## Target (set before the measured run)

**At least 70% of the v0.2 glossary terms in the top 100 candidates, in both directions
(en→th and th→en).** This is the target proposed in PAR-70, unchanged.

Stated up front: v0.2 was the development set while the extractor was built (PAR-68), so
it is not held out. The development check in the PAR-68 commit was 18 of 28 terms (64%) in
the top 100 in both directions, below the target. The defaults were not tuned on ja-v0.1,
vi-v0.1 or th-fleurs-v0.1, which were not run before this measurement.

## How to read these numbers

> **The glossaries are drafts written from these same documents, and none is
> native-reviewed.** The v0.2 test set was reviewed by an LLM, not a native speaker
> (PAR-42); ja-v0.1, vi-v0.1 and th-fleurs-v0.1 are unreviewed. So recall here is recall
> of a glossary drawn from the same text the extractor reads: the favourable case.

- **Small glossaries.** 22 to 28 terms and 369 to 694 pairs per dataset: one term moves
  recall by about 4 points.
- **Recall at k** counts a glossary term as found when one candidate in the top k has
  both its source and its target term (compared with the profile's `term_pattern`, so
  "claim" and "claims" are one term). A right source term with a different target does
  not count.
- **Precision** cannot be read from a glossary this small: a correct candidate the
  glossary lacks would count as wrong. The top 50 v0.2 en→th candidates were labelled
  instead, in [`labels.csv`](labels.csv), **by an LLM (Claude Opus 5.5), not a native
  speaker**. `term`: a term or fixed legal expression a glossary could hold, correctly
  translated. `not-term`: a correct pair, but a general word or drafting formula.
  `wrong-pairing`: the target is not the source's translation, often a longer or shorter
  phrase around it.
- **Japanese** uses script-run tokens (PAR-71 chose no word tokenizer), so a kanji
  compound is one token and a term inside a longer compound (保険料 inside
  保険料積立金) cannot be a candidate on its own. Its numbers are reported as they are,
  not tuned.
- **v0.2 is not held out** (see the target above).

## Results

Default options (`min_count` 3, `max_tokens` 5). Regenerate with:

```bash
uv run parlance glossary measure-extraction --out docs/results/2026-11-25-glossary-extraction-public --labels docs/results/2026-11-25-glossary-extraction-public/labels.csv
```

| Dataset | Direction | Pairs | Terms | Recall@25 | Recall@50 | Recall@100 | Recall@200 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| v0.2 | en→th | 369 | 28 | 8/28 (29%) | 12/28 (43%) | 18/28 (64%) | 20/28 (71%) |
| v0.2 | th→en | 369 | 28 | 8/28 (29%) | 12/28 (43%) | 18/28 (64%) | 20/28 (71%) |
| ja-v0.1 | en→ja | 694 | 23 | 4/23 (17%) | 6/23 (26%) | 8/23 (35%) | 9/23 (39%) |
| vi-v0.1 | en→vi | 496 | 26 | 7/26 (27%) | 10/26 (38%) | 14/26 (54%) | 22/26 (85%) |
| th-fleurs-v0.1 | en→th | 497 | 22 | 8/22 (36%) | 13/22 (59%) | 17/22 (77%) | 20/22 (91%) |

Target (at least 70% of the v0.2 glossary terms in the top 100, en→th and th→en): **not reached**.

| Precision@k | 10 | 25 | 50 |
| --- | ---: | ---: | ---: |
| v0.2 en→th | 9/10 (90%) | 17/25 (68%) | 27/50 (54%) |

Top 50 labelled by an LLM (Claude Opus 5.5), not a native speaker: 27 term, 11 not-term, 12 wrong-pairing.

Full per-term ranks are in [`results.json`](results.json).

## What it means

- **The target is missed.** 18 of the 28 v0.2 terms are in the top 100 in each
  direction (64%; 20 terms, 71%, in the top 200). The misses:
  - **Rare terms rank low.** dividend and liquid assets occur in only 3 pairs, and
    shareholder and financial statement in 5 to 9. They are found, at ranks 109 to 278,
    below frequent general words.
  - **Thai context words that always come with the term** make the extractor pick the
    longer phrase as the translation: imprisonment → ระวางโทษจำคุก ("liable to
    imprisonment"), bankrupt → บุคคลล้มละลาย ("bankrupt person"), life insurance
    business → ประกอบธุรกิจประกันชีวิต ("undertake life insurance business"),
    Secretary-General → the full title เลขาธิการคณะกรรมการกำกับและส่งเสริม… A reviewer
    fixes these by trimming the target. Recall does not count them.
  - security deposit and life insurance contract are paired with fragments or
    extensions of their Thai term.
- **The top of the list is usable.** 9 of the top 10 and 27 of the top 50 v0.2 en→th
  candidates are terms (LLM-labelled). Most wrong pairings are a phrase one word longer
  or shorter than the term, which a reviewer corrects in the file rather than rejects.
- **The general-domain sets do better at k = 200** (vi 85%, th-fleurs 91%): their terms
  are common nouns and place names. **Japanese is weak** (35% at k = 100) because of the
  script-run tokens described above.
- **What it saves:** a reviewer reading the top 200 rows for v0.2 finds 20 of the 28
  glossary terms already paired, plus legal terms the glossary does not have (section,
  paragraph, Commission, Minister, juristic person). It is a starting list for a
  person, not a glossary: every row needs a decision before import.
