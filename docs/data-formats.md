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

Translationese pack JSON (PAR-219; `src/parlance/profiles/translationese/<code>.json`, UTF-8,
Thai written as text): one file per language, named by the profile's code. A language with
no file has no pack, and the naturalize rewrite uses the general categories only.

```json
{
  "language": "th",
  "version": 1,
  "review": {"status": "unreviewed", "reviewer": null, "reviewed_on": null},
  "patterns": [
    {
      "id": "padding_verb",
      "category": "part_of_speech",
      "avoid": "ทำการ or มีการ in front of a verb that can stand alone",
      "prefer": "the verb itself",
      "examples": [{"before": "บริษัทจะทำการตรวจสอบเอกสาร", "after": "บริษัทจะตรวจสอบเอกสาร"}],
      "regex": "(?<!วัน)(?<!กระ)ทำการ"
    }
  ],
  "native_examples": [
    {
      "domain": "insurance",
      "genre": "insurance policy wording",
      "text": "…written natively, copied verbatim…",
      "source": "the document and the part quoted",
      "url": "https://…",
      "retrieved": "2026-12-20",
      "licence": "why it may be committed and shown"
    }
  ]
}
```

- `category` is one of the general kinds, for every language: `clause_structure`,
  `part_of_speech` (nominalisations, passives), `kept_references` (pronouns the target
  drops), `calques` (connectors, idioms), `literal_labels` (headers, labels), `register`,
  `formatting` (untranslated fragments, non-native punctuation or spacing).
- `id` is lowercase `[a-z0-9_]`, unique in the pack. Each pattern needs at least one
  before/after pair; the prompt shows the first.
- `regex` (optional) is matched on the profile's normalized text and counted by the
  pattern rate of `eval-naturalness`; leave it null when no regex can see the pattern.
  It must find its own `before` examples and not their `after`.
- `native_examples` are optional. The rewrite shows the first one whose `domain` is the
  request's domain, and none without a domain.
- `review.status` is `unreviewed` until a native speaker checks the pack; `reviewed` needs
  `reviewer` and `reviewed_on`. Bump `version` when the patterns change.
- Unknown fields are refused.
