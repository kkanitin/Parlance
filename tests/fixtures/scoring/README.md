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
  aligned to, or `omitted_count` where lengths alone cannot say which sentence was
  dropped; optionally `groups`, the exact `[source indices, target indices]` groups.
- `gates` (PAR-191): each L1 gate's outcome (`true` passes, `false` fails);
  `gate_evidence` the evidence kinds a failing gate must give.
- `format` (PAR-223): the evidence kinds of the format gate (`[]` = passes).
- `terminology` (PAR-192): the document's `adherence` and `consistency` scores (0-100, or
  `null` when the part does not apply), against the pair's inline `glossary`.
- `translationese` (PAR-194): `literal` or `natural`, two translations of one source. The
  opt-in `tests/integration/test_scoring_critic_live.py` (`-m live_llm`, paid) checks that
  a real critic gives the literal one more translationese annotations.

The tests that read this file (`tests/unit/test_scoring_alignment.py` and the other
`test_scoring_*.py`) assert every `expect` entry; change a pair and its `expect` together.
`tests/unit/test_scoring_end_to_end.py` (PAR-197) sends every pair with an `alignment`,
`gates`, `format` or `terminology` entry through `POST /score` (fake critique.v2 critic,
fake COMET-QE, offline and torch-free) and asserts that entry on the returned scorecard.
It also fails when a pair has an `expect` key no test reads. `translationese` is asserted
only by the paid live test, never offline or in CI.
