# Playbook: add a genre, or a genre in a new language

How to teach Parlance what a kind of text looks like when it is *written* in a language:
its fixed phrases, its digits, its list punctuation and a few native excerpts. This is data,
not code. Nothing in the code names a language or a genre, and a language without an entry
keeps working as before.

Thai `legislation` and `general_prose` are the worked examples, in
[`th.json`](../src/parlance/profiles/translationese/th.json). What each piece is worth there,
and what is on by default, is in [ADR 0016](adr/0016-genre-defaults.md).

Steps: [1. Is it worth it?](#1-is-it-worth-it) · [2. Native sources](#2-native-sources) ·
[3. The entry](#3-the-entry) · [4. Native review](#4-native-review) · [5. Try it](#5-try-it) ·
[6. Measure it](#6-measure-it)

## 1. Is it worth it?

Read about ten outputs next to native text of the same genre and list what gives them away.

- **Digits or list endings:** a rule fixes these, with no model call, and this is the piece with
  a measured gain. Add an entry with only `digits` and `list_item_end`; that is a complete entry.
- **Fixed phrases the genre always uses:** add `set_phrases`.
- **The general feel of the text:** add `native_examples`. This is the weakest reason. Try
  the rewrite with no language data first (`--features …,naturalize`).

Set phrases and excerpts only work through the opt-in flags. For Thai they were not shown to
beat the plain rewrite, so start with the formatting.

## 2. Native sources

- Use text **written in the language**, never translated into it. An official translation of a
  foreign law is not native text.
- It must be free to commit, and each excerpt records its URL, retrieval date and licence
  reason. A share-alike licence also goes in `LICENCES.md` next to the packs.
- **Never use a document a test set is built from.** Thai legislation comes from the Non-Life
  Insurance Act because the test set is the Life Insurance Act. A unit test refuses an excerpt
  that shares 40 characters in a row with `data/public/`.

## 3. The entry

Packs are `src/parlance/profiles/translationese/<language>.json`; the fields are in
[data formats](data-formats.md). In an existing pack, add the entry under `genres` and bump
`version`. For a language with no pack, create the file. A pack also needs its `language` and
at least one translationese pattern, even if you only want the formatting:

```json
{
  "language": "<language>",
  "version": 1,
  "review": {"status": "unreviewed", "reviewer": null, "reviewed_on": null},
  "patterns": [
    {
      "id": "<short_name>",
      "category": "calques",
      "avoid": "<what a translated text does>",
      "prefer": "<what a native text does>",
      "examples": [{"before": "<translated-sounding>", "after": "<native>"}]
    }
  ],
  "genres": {
    "<genre>": {"digits": null, "list_item_end": ""}
  }
}
```

Make the pattern a real one: the `language_pack` feature shows it to the rewrite.

- The genre key is lowercase `[a-z0-9_]`. Reuse an existing key when the genre is the same,
  so that one `--genre` works for every target language.
- Leave out what the genre has no convention for. A null `digits` means "as the model wrote
  it", not "Arabic".
- **`digits` and `list_item_end` are on by default** for every request that names the genre.
  Before you set `digits`, check that at least 90% of your native texts with a number use only
  those digits.
- For each set phrase, name the native text and section it was found in.

## 4. Native review

An entry is `unreviewed` until a native speaker has decided on every phrase and excerpt.
Then it is `self-reviewed` if they work on the project and `reviewed` if they are
independent. Say which one wherever a result is shown. A model's opinion is not a review.

## 5. Try it

```bash
uv run pytest tests/unit/test_translationese_packs.py tests/unit/test_genre_conventions.py
uv run parlance translate --genre <genre> --from en --to <language> --dry-run \
  --features domain,glossary,register,naturalize,genre_rewrite,locale_formatting "…"
```

The first line checks the format, the regexes and the leakage rule. A warning in the second
means the language has no entry under that key.

## 6. Measure it

Compare the steps on one shared draft, so that draft noise does not decide:

```bash
B=domain,glossary,register,context,memory,stable_prefix
uv run parlance eval --set <test set> --genre <genre> --share-answers \
  --features $B --features $B,naturalize --features $B,naturalize,genre_rewrite \
  --features $B,naturalize,genre_rewrite,locale_formatting
uv run parlance eval-score runs/<id> --no-critic
uv run parlance eval-naturalness runs/<id> --against runs/<id> --genre "<as a reader would say it>" \
  --variant-a "<baseline label>" --variant-b "<variant label>"
```

- **Fix the rule before the run,** and commit it. The one used for Thai is in the
  [PAR-239 write-up](results/2026-12-24-naturalness-ablation-by-genre/README.md#decision-rule).
- **Do not trust the judge alone.** On en→th it disagreed with a native speaker on 10 of 24
  decided items and favoured the rewrite (PAR-232), and in PAR-239 it chose the rewrite in all
  15 general items where the native speaker chose it in 7. Have a native speaker rank a blind
  sample, of well over 30 items if you expect a small gain.
- **Read every new L1 failure and meaning flag.** A rewrite that reads well and says something
  else is worse than a stiff draft.
- With no native speaker, report the direction and critical errors only, and leave the
  rewrite off.
