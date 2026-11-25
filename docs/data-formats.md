# Data rules and file formats

What data may enter the repository, and the column formats of the glossary, translation
memory and test set files.

## Data rules

- No client or confidential data, ever. Only public bilingual documents or
  synthetic text.
- `data/raw/` and `runs/` are git-ignored.
- `data/glossary.csv` (15 terms), `data/translation_memory.csv` (12 segment
  pairs) and `tests/fixtures/smoke.jsonl` (10 segments) are **synthetic
  smoke-test fixtures**, marked as such (`origin` = `synthetic`).
- `tests/fixtures/logistics_domain/` is a synthetic toy domain (8 terms, 6 memory pairs,
  8 test items) for the [new-domain playbook](playbook-new-domain.md).
- `data/public/<version>/` holds public test sets built from documents listed
  with source and licence in its `sources.json` (`origin` = `public`).

## File formats

Glossary CSV: `term_id, source_lang, target_lang, [source_locale, target_locale,]
domain, source_term, target_term, forbidden_variants (pipe-separated), notes`.
Empty locale means any locale. Each row is one direction; `glossary import`
also stores the reverse by default (`--one-way` to disable). Forbidden
variants are not reversed.

Glossary candidates CSV (written by `parlance glossary extract`, PAR-46): the glossary
columns, then `decision`, then evidence columns `score, source_count, pair_count,
alternatives, example_source, example_target, existing_target`. It is UTF-8 with a BOM
so Excel shows Thai. **Every row needs a person's decision before import:** set
`decision` to `accept` or `reject` (and correct the terms, add `forbidden_variants` or
`notes` if needed). Whenever a glossary CSV has a `decision` column, `glossary import` and
`--glossary-csv` load only `accept` rows, skip `reject` rows, and refuse the whole file,
naming the line, if any row is empty or has another value. A glossary CSV without the
column loads every row as before; the evidence columns are ignored. Terms are written in
normalized form (lowercase). `alternatives` lists other translations seen for the
source term, as `term (pairs) | ...`; a losing variant can go into `forbidden_variants`.
`existing_target` is set when the row conflicts with `--glossary-csv`: the row reuses that
entry's `term_id`, so accepting it replaces the old target in Postgres (upsert).

Translation memory (`.csv` or `.jsonl`): `source_lang, target_lang,
[source_locale, target_locale,] domain, source_text, target_text, origin
("public" | "synthetic")`. Empty locale means the language profile's default
locale (en-GB, th-TH); search matches locales exactly. Each row is one
direction; `memory import` also stores the reverse by default (`--one-way` to
disable), because an approved pair is a valid example both ways. Source texts
are embedded with `PARLANCE_EMBEDDER` and the embedder name is stored with each
vector. Re-importing the same rows adds nothing (unique content hash).

Test set JSONL: `id, source_lang, target_lang, [source_locale, target_locale,]
domain, doc_id, context_before, source, reference, register, expected_terms[]
(glossary term_ids), origin ("public" | "synthetic"), [review_status
("pending" | "approved" | "fixed")]`. Rejected items are removed, not kept
with a status.
