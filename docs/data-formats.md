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
  ],
  "genres": {
    "legislation": {
      "set_phrases": [
        {
          "replaces": "as the case may be",
          "phrase": "แล้วแต่กรณี",
          "found_in": "the native text and section that uses it"
        }
      ],
      "digits": "๐๑๒๓๔๕๖๗๘๙",
      "list_item_end": "",
      "native_examples": []
    }
  }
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
- `native_examples` are optional. For a request with no genre, the rewrite shows the first
  one whose `domain` is the request's domain, and none without a domain.
- `genres` is optional (PAR-234); a pack without it loads as before and keeps its id. Keys
  are lowercase `[a-z0-9_]` and are what a request's `genre` (`--genre`) names. Every field
  of an entry is optional:
  - `set_phrases`: the genre's fixed phrases. `replaces` is the source construction,
    `phrase` the native one (`…` marks an open slot), `found_in` a native text that uses it.
  - `digits`: the ten digits the genre writes numbers with, 0 to 9 in order.
  - `list_item_end`: what ends a list item; `""` means nothing, so an English `;` goes.
    For both of these, null or absent means the genre has no convention. The
    `locale_formatting` feature applies them to the output (PAR-236,
    [usage](usage.md#locale-formatting)), **by default** in a named LLM mode when the request
    names the genre. Set them only if native text really does this
    ([playbook](playbook-new-genre.md)).
  - `native_examples`: as above. With `language_pack` the rewrite shows the first one for the
    request's domain, or else the entry's first. `genre_conventions` and `genre_rewrite`
    (PAR-235, [usage](usage.md#genre-conventions-in-the-prompts)) show all of them and the
    set phrases.
- **Fallbacks:** a genre the pack has no entry for gets the language's patterns and no
  excerpt; a language with no pack gets the general categories.
- **Digits and list punctuation never reach a prompt:** they are applied to the output by rule.
- **Leakage:** no excerpt may share 40 characters in a row, spaces aside, with anything in
  `data/public/` (a unit test checks). At run time an excerpt that repeats one of the
  request's `memory_exclude` texts (in an eval: the item's source and reference) is passed
  over. Set phrases are not checked: they are short formulas that any text of the genre uses,
  test references included.
- `review.status` is `unreviewed` until a native speaker checks every entry. Then it is
  `self-reviewed` if they work on the project and `reviewed` if they are independent; both
  need `reviewer` and `reviewed_on`. Bump `version` when the patterns or genre entries change.
- Unknown fields are refused.
