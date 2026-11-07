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
uv run parlance dataset review-agreement review_a.csv review_b.csv   # overlap sample
# review-import rewrites the test set in place: run it on a new version, never on v0.1
cp data/public/v0.1/* data/public/v0.2/
uv run parlance dataset review-import data/public/v0.2/test_set.jsonl review_<name>.csv
```

## What each row shows

| Column | Meaning |
|---|---|
| `id`, `direction`, `doc_id` | Item identity. `en->th` items have the official Thai text as reference; `th->en` items have OIC's English translation as reference. |
| `context_before` | Text shown to the translator before the source, e.g. the provision a numbered list item belongs to. Not part of the item: don't judge its translation. |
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
  Only add a term whose glossary source term appears in the source as written:
  "agent or broker" does not contain "life insurance broker", so don't add that
  term there. The glossary matcher works from the source, and the dataset tests
  reject labels it can't find.

**reject**: the item cannot be fixed with a small edit:
- source and reference do not say the same thing (misaligned);
- either side is truncated, garbled or mostly page furniture (headers, page
  numbers, signatures);
- the text is not meaningful even with its `context_before` (e.g. a list
  fragment whose context is empty or belongs to a different provision).

Judge numbered list items (`(1) a company;`) and introductory clauses
(`Section 33 No company shall:`) together with `context_before`. The
translator sees that context too, so an item that makes sense with it is
**not** a fragment: accept or fix it like any other item.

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

Reviewer A reviews every item. Reviewer B independently reviews a seeded
sample of at least 100 items, exported with `--sample` and `--seed`:

```bash
uv run parlance dataset review-export data/public/v0.1/test_set.jsonl \
  --glossary-csv data/public/v0.1/glossary.csv \
  --sample 120 --seed 29 --out review_reviewer_b.csv
```

The sample is stratified by direction and document: every (direction,
document) pair gets at least one item and the rest are allocated in
proportion. It covers every document in the set (`oic-insurance-acts@0.1`
has only one, the Life Insurance Act). The same test set, size and seed
always give the same sheet, so record the size and seed.

Keep the two reviews independent:
- Give reviewer B a fresh export, not a copy of reviewer A's sheet. B must not
  see A's decisions, or any machine pre-screen columns
  (`prescreen_flags`, `prescreen_note`) added to A's sheet.
- Reviewers do not discuss items until both sheets are finished.

Then run `review-agreement` on the two sheets (it compares the items both
decided) and record the item count, sample seed, percent agreement and
Cohen's kappa in the dataset README. If kappa is below 0.6, clarify this
guideline where the confusion shows (the confusion table points to the
decisions involved) before settling disagreements. Disagreements are
settled by discussion before the final import, and the agreed decision is
the one imported.
