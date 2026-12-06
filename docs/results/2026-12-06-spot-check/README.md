# Spot check: critical errors on other domains and languages (PAR-212)

Does the final configuration produce critical errors outside Thai↔English insurance?
This checks the L1 critical gates only. **It makes no quality claim.**

> **Unreviewed sets, critical errors only.** `jlt-insurance-acts` v0.1 (ja),
> `fleurs-vi-en` v0.1 (vi) and `fleurs-th-en` v0.1 (th-fleurs) are **unreviewed**. vi and
> th-fleurs are general-domain FLORES sentences, not insurance. Only L1 gate results are
> reported here. The other numbers in the committed scorecards are not quality results,
> and they must never be averaged with the in-domain insurance results. **The failures
> below were classified by Claude, not by a native reviewer.**

## Result

**The gates fired on 7 of 150 items. One is a real error, and none changes a value or
reverses a meaning.**

| Set | Direction | Items | L1 failed | Real errors |
|---|---|---|---|---|
| ja-v0.1 | en→ja | 26 | 2 | 2 convention errors: Roman item numbers kept, value right |
| ja-v0.1 | ja→en | 24 | 2 | 1 addition (a031-05); 1 gate false positive |
| vi-v0.1 | en→vi | 25 | 1 | 0: gate false positive |
| vi-v0.1 | vi→en | 25 | 1 | 0: gate false positive |
| th-fleurs-v0.1 | en→th | 25 | 0 | – |
| th-fleurs-v0.1 | th→en | 25 | 1 | 0: gate false positive |

The failures by id:

- **`insurance-act-a006-12-en-ja` and `insurance-act-a080-05-en-ja`: a convention error.**
  The output keeps the item numbers "(xi)" and "(iv)". Japanese statutes number these
  十一 and 四, as the reference does. The number is right, but the form is not Japanese
  statute style. The facts gate reports "(xi)" as missing, even though the output
  contains "(xi)" verbatim.
- **`insurance-act-a031-05-ja-en`: a real addition.** The source says 前条, "the
  preceding Article". The output writes "Item (iii): Article 30 (the preceding Article):".
  The article number is correct, but it is not in the source. The facts and identifiers
  gates fired, and so did the extra-text flag.
- **`insurance-act-a028-05-ja-en`: a gate false positive (negation).** 告知をせず …
  勧めた is rendered "recommended that … refrain from making disclosure". The meaning is
  right. The negation gate wants an explicit "not".
- **`fleurs-test-s1748-en-vi`: a gate false positive (time).** "11:35 pm" becomes
  "23 giờ 35 phút", a correct 24-hour rendering. The facts gate doesn't read it as the
  same time.
- **`fleurs-test-s1913-vi-en`: a gate false positive (negation).** "không giống" is
  rendered "is unlike", which is correct.
- **`fleurs-test-s1819-th-en`: a gate false positive (negation).** "ไม่เหมือนใคร" is
  rendered "unique", which is correct.

**What this shows.** On these samples, the configuration tuned for Thai insurance didn't
cause critical errors in Japanese, Vietnamese or general-domain Thai. The gates are
noisier on idioms and on number formats outside the Thai insurance profile: 4 of the 7
failures are false positives.

There were no errors or numbering failures in 150 translations. One output was flagged
for extra text: a031-05, above.

## Setup

- **Samples:** the committed, seeded S subsets: `test_set.s.jsonl`, seed 20261108,
  stratified by direction, document, labelled terms and memory match, 50 items per set.
  - ja-v0.1: 26 en→ja and 24 ja→en.
  - vi-v0.1 and th-fleurs-v0.1: 25 per direction.
- **Configuration:** the final one from PAR-209:
  - Sonnet 5.5 at temperature 0.
  - `full` + `stable_prefix` on `translate.v3@8e3ebf8f`
    (`PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`).
  - `--target-locale en-US`.
  - Each set's own glossary and translation memory.
  - Concurrency 8, git `3b22be8`.
- **Scoring:** `eval-score --no-critic` (no model call) on the fixed scorer, PAR-224 and
  PAR-225 included. Only the L1 gates are reported.
- **Recorded:** all three runs in Postgres (`experiments record`).
- **Spend:** $0.29 for translation.

Reproduce, for each `<set>` in `ja-v0.1`, `vi-v0.1` and `th-fleurs-v0.1`:

```bash
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run --extra comet parlance eval \
  --set data/public/<set>/test_set.s.jsonl \
  --features domain,glossary,register,context,memory,stable_prefix \
  --glossary-csv data/public/<set>/glossary.csv \
  --memory-file data/public/<set>/translation_memory.csv \
  --target-locale en-US --concurrency 8
uv run --extra comet parlance eval-score runs/<id> --no-critic
```

## Files

- **`ja-v0.1/`** (`20261206T072235Z`), **`vi-v0.1/`** (`20261206T072257Z`) and
  **`th-fleurs-v0.1/`** (`20261206T072318Z`): `manifest.json`, `summary.md`,
  `comparisons.json`, `scorecard.json` and `scorecards.jsonl`. The scorecards hold scores
  only, no text.
- **Not committed:** the outputs, in the git-ignored run folders.
