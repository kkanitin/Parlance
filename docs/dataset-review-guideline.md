# Native-speaker review guideline (public test sets)

Reviewers are native Thai speakers who know insurance terminology. Each
reviewer gets a review sheet (CSV, opens in Excel or Google Sheets) with one
row per test item, and fills in the decision columns. The goal is a set of
references that a professional insurance translator would accept, and
expected-term labels that really are required in a correct translation.

```bash
uv run parlance dataset review-export data/public/v0.1/test_set.jsonl \
  --glossary-csv data/public/v0.1/glossary.csv --out review_<name>.csv
# ... reviewer fills the sheet ...
uv run parlance dataset review-import data/public/v0.1/test_set.jsonl review_<name>.csv
uv run parlance dataset review-agreement review_a.csv review_b.csv   # overlap sample
```

## What each row shows

| Column | Meaning |
|---|---|
| `id`, `direction`, `doc_id` | Item identity. `en->th` items have the official Thai text as reference; `th->en` items have OIC's English translation as reference. |
| `source`, `reference` | The text to translate and the human reference translation. |
| `expected_terms`, `expected_terms_text` | Glossary terms the translation must use (`insured → ผู้เอาประกันภัย`). |
| `decision` | **Fill in:** `accept`, `fix` or `reject`. Leave empty if you skip the row. |
| `corrected_reference` | With `fix`: the corrected reference (whole text). |
| `corrected_expected_terms` | With `fix`: corrected term ids, pipe-separated (`pub-001\|pub-004`), or `-` for none. Empty keeps the existing labels. |
| `reviewer`, `comment` | Your name or initials, and any note. |

## Decisions

**accept**: the reference is a correct and complete translation of the
source, and every listed term is used and required.

**fix**: the item is usable after a correction:
- the reference has a real error: wrong meaning, an omission or addition that
  changes meaning, wrong insurance term, garbled characters;
- a listed expected term is not actually required (e.g. the reference
  legitimately paraphrases it), or a clearly required glossary term is missing.

**reject**: the item cannot be fixed with a small edit:
- source and reference do not say the same thing (misaligned);
- either side is truncated, garbled or mostly page furniture (headers, page
  numbers, signatures);
- the text is not meaningful on its own (e.g. a bare list fragment).

## Acceptable variation (do not "fix")

- Word order, sentence splits or joins, and legal-drafting style choices that
  keep the meaning.
- Thai digits vs Arabic digits; Buddhist Era vs Common Era years when the
  other side states the same date (e.g. "B.E. 2566 (2023)" vs "พ.ศ. ๒๕๖๖").
- Synonyms that are standard in Thai insurance regulation, unless the glossary
  lists one of them as a forbidden variant.
- Capitalisation of defined terms in English ("Company" vs "company").

The English side is OIC's unofficial translation. Prefer fixing an English
reference only when it is wrong, not when it is merely less idiomatic.

## Agreement check

Two reviewers independently review the same sample of at least 50 items
(both directions, at least three documents). Run `review-agreement` on their
two sheets and record the item count, percent agreement and Cohen's kappa in
the dataset README. Disagreements are settled by discussion before the final
import, and the agreed decision is the one imported.
