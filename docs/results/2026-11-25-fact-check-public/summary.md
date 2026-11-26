# Fact check on the public test sets (PAR-159)

How often the fact check (PAR-158: numbers, amounts, percentages, IDs and dates compared
between a source and its translation) flags a correct human translation, and how many
seeded errors it catches. Offline and deterministic: no model call, seed 159.

## Target (set before the measured run)

- **False positives:** at most **2%** of the items of each public test set and direction
  flagged and labelled a false positive.
- **Seeded errors:** at least **95%** caught of each kind, over the items where the kind
  can be seeded.

Stated up front: a probe run before the target was written showed how many references
are flagged, so the false-positive target is not blind. The seeded errors had not been
run. The checker was built with these test sets in the repository and v0.2 item 1 is
one of its acceptance criteria: **none of the sets is held out**, so these numbers are
the favourable case. The target did not say how to pool datasets; the pooled row leaves
out v0.1 (see below), and with v0.1 every kind still meets it (1505/1523, 22/22,
113/116).

## How to read these numbers

> **No reference here is native-reviewed.** The `oic-insurance-acts` v0.2 references
> are **LLM-reviewed, not native** (two ChatGPT reviewers, PAR-42). v0.1, ja-v0.1,
> vi-v0.1 and th-fleurs-v0.1 are **unreviewed**. Every flag was labelled **by an LLM
> (Claude Opus 5.5), not a native speaker**, in [`labels.csv`](labels.csv):
> `false-positive` (the reference is right) or `reference-error`.

- **Items, per direction.** Every test set holds each pair twice, once per direction,
  and the check is not symmetric (a calendar issue is raised on a Thai translation
  only), so each direction is reported on its own. A flag usually shows up in both.
- **v0.2 is v0.1 after review**, mostly the same pairs. Both are reported; the pooled
  catch rate counts v0.2 only, so the same pairs are not counted twice.
- **Seeded errors** are injected into references the check passes, one per item:
  - `wrong-digit`: one digit inside a fact becomes another digit of the same script
    (Thai, full-width or ASCII). Kanji numerals are not changed, so in ja-v0.1 it covers
    the English references and the full-width digits of the Japanese ones.
  - `be-year-unconverted`: a Buddhist Era year in a Thai reference is replaced by its
    Common Era year, digits only, any พ.ศ. marker kept (พ.ศ. ๒๕๓๕ → พ.ศ. ๑๙๙๒): what a
    translation that copied the source's year would write.
  - `dropped-amount`: an amount (a number with a currency) is cut from the reference.
- **Small samples.** 12 pooled items take a Buddhist Era year and 60 an amount (2 each in
  vi-v0.1 and th-fleurs-v0.1); `n/a` means the kind cannot be seeded (no amounts or
  Buddhist Era years in ja-v0.1). Every rate shows its counts.
- **General-domain sets have few facts:** 72 of 347 vi-v0.1 items and 75 of 349
  th-fleurs-v0.1 items have one on either side.

## Results

Regenerate with:

```bash
uv run parlance eval-facts --out docs/results/2026-11-25-fact-check-public --labels docs/results/2026-11-25-fact-check-public/labels.csv
```

| Dataset | Direction | Items | With facts | Flagged | False positives | Reference errors |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| v0.1 | en→th | 320 | 320 | 0 | 0/320 (0.0%) | 0 |
| v0.1 | th→en | 320 | 320 | 0 | 0/320 (0.0%) | 0 |
| v0.2 | en→th | 311 | 311 | 0 | 0/311 (0.0%) | 0 |
| v0.2 | th→en | 311 | 311 | 0 | 0/311 (0.0%) | 0 |
| ja-v0.1 | en→ja | 334 | 272 | 1 | 1/334 (0.3%) | 0 |
| ja-v0.1 | ja→en | 334 | 272 | 1 | 1/334 (0.3%) | 0 |
| vi-v0.1 | en→vi | 347 | 72 | 1 | 1/347 (0.3%) | 0 |
| vi-v0.1 | vi→en | 347 | 72 | 1 | 1/347 (0.3%) | 0 |
| th-fleurs-v0.1 | en→th | 349 | 75 | 5 | 5/349 (1.4%) | 0 |
| th-fleurs-v0.1 | th→en | 349 | 75 | 1 | 1/349 (0.3%) | 0 |

False-positive target (at most 2% per test set and direction): met.

| Dataset | wrong-digit | be-year-unconverted | dropped-amount |
| --- | ---: | ---: | ---: |
| v0.1 | 522/531 (98.3%) | 10/10 (100.0%) | 55/56 (98.2%) |
| v0.2 | 508/513 (99.0%) | 10/10 (100.0%) | 54/56 (96.4%) |
| ja-v0.1 | 201/204 (98.5%) | n/a | n/a |
| vi-v0.1 | 138/138 (100.0%) | n/a | 2/2 (100.0%) |
| th-fleurs-v0.1 | 136/137 (99.3%) | 2/2 (100.0%) | 2/2 (100.0%) |
| **All but v0.1** | **983/992 (99.1%)** | **12/12 (100.0%)** | **58/60 (96.7%)** |

Seeded-error target (at least 95% of each kind caught, all but v0.1): met.

Every flag with its reasons and label, and every missed seeded error with its context,
is in [`results.json`](results.json).

## What it means

- **Both targets are met, and no reference error was found.** All 10 flagged items are
  false positives.
- **The Buddhist Era rule fires on correct general-domain Thai.** 4 of the 5 th-fleurs
  en→th flags are news sentences that keep Common Era years (สิงหาคม 2011), which is
  normal outside legal and official text. The rule is right for Thai insurance and legal
  documents (v0.1 and v0.2 raise none). A needs-review rule (PAR-160) should consider
  whether to apply it outside those domains.
- **The other false positives** are a relative reference (第一節から前節まで, "Section 1 to
  the preceding section", for "Sections 1 through 4"), a spelled-out Vietnamese numeral
  the profile does not read (đôi mươi, "his 20s"), and a Thai reference that mixes in the
  English word "and" (06.30 and 07.30 น.), so 06.30 is not read as a time. The checker
  was not changed for them: that would tune it to this test set.
- **Every seeded error missed is a limit of comparing distinct values.** In all 18
  wrong-digit misses the new value is one the source also has, and the old value is
  still matched in the translation: section 44 cites section 43 twice, and when one ๔๓ becomes
  ๔๔ (section 44's own number), both values are still on both sides. In all 3
  dropped-amount misses the same amount is in the translation a second time (100,000
  baht, twice in section 92). Comparing counts would catch these, but would also flag
  correct translations that name a value more or fewer times than the source (a
  pronoun for a repeated section number). It is left as a known limit.
- **A Buddhist Era year left unconverted is caught two ways:** 11 of the 12 pooled are
  years with an era marker, which now read as a different year (missing and extra); 1 is
  a date without one, caught by the calendar rule.
