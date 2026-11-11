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
