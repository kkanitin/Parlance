# Scoring fixtures (synthetic)

Small hand-made Thai↔English insurance pairs shared by the translation scoring tests
(PAR-188). **Synthetic**: written for this repository; no customer or public document went
into them. **Unreviewed**: no native speaker has checked the Thai. Not a golden evaluation
dataset: each pair exists to make one gate or layer pass or fail.

| File | Contents |
|---|---|
| `pairs.jsonl` | one pair per line: `id`, `source_lang`, `target_lang`, `source`, `translation`, optional `reference` and `glossary`, and `expect` (the outcome the tests assert) |

`expect` keys, each read by the tests of one story:

- `alignment` (PAR-190): `omitted_source`, the source sentences no translation text is
  aligned to; optionally `groups`, the exact `[source indices, target indices]` groups.

The tests that read this file (`tests/unit/test_scoring_alignment.py` and the other
`test_scoring_*.py`) assert every `expect` entry; change a pair and its `expect` together.
