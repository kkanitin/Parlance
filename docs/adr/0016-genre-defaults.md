# ADR 0016 — Genre defaults: formatting on, the naturalize rewrite opt-in

**Status:** proposed · 2026-12-24

## Context
Epic PAR-230 built three things to make a translation read as if it had been written in the
target language, for a genre the request names:

- **the naturalize rewrite** (`naturalize`), with a meaning check that sees the source (PAR-237);
- **genre data** in the rewrite's prompt (`genre_rewrite`): set phrases and native excerpts
  (PAR-235);
- **locale formatting** (`locale_formatting`): the genre's digits and list endings, by rule,
  with no model call (PAR-236).

All were off by default. The question was which to turn on, for Thai `legislation` and
`general_prose`. The rule was committed before any output existed (commit `9273db7`).

The naturalness judge is not trusted for en→th (PAR-232), so it could veto a default but not
grant one. That took the project owner's blind ranking.

## Measurement
Sonnet 5.5, one shared draft for all steps ([write-up](../results/2026-12-24-naturalness-ablation-by-genre/README.md); $21.43).
The owner, a native Thai speaker who built the pipeline, ranked 30 items blind: a
**self-review**, not an independent one.

| Rewrite against its own draft, en→th | Statute | General | Pooled |
|---|---|---|---|
| Owner's rate | 60.0 [33.3, 86.7] | 46.7 [20.0, 73.3] | **53.3 [36.7, 70.0]** |
| Judge's rate (not trusted) | 74.0 [67.0, 81.0] | 81.6 [75.3, 88.2] | – |
| Cost per segment | 1.8× | 3.8× | – |
| Time per segment | 2.3× | 2.8× | – |

| Formatting on the plain draft, statute en→th | Tuning set | 50 unseen items |
|---|---|---|
| New L1 failures | 0 | 0 |
| L2 term adherence | 100.0, unchanged | 97.3, unchanged |
| Δ chrF | +0.7* | +0.7* |
| Δ COMET | +1.06 [+0.59, +1.61] | +1.01 [+0.59, +1.49] |

\* significant. All native statute texts with a number use only Thai digits; 58% of the
baseline's do.

## Decision
- **The rewrite stays opt-in, for both genres.** It is safe (no new L1 failure, no drop in term
  adherence, no rise in meaning flags), but the owner's ranking does not show that it reads
  better. The interval is wide: this says "not shown", not "no better".
- **Locale formatting is on by default for a request that names a genre.** Both Thai genres
  meet the rule. In general text it changed nothing here, because the drafts already followed
  the convention.
  - It applies to every named LLM mode, since `translate` and the API default to `glossary`.
  - It is added per request (`GENRE_DEFAULTS`, `resolve`), not to the modes' own flags.
  - It follows any entry with formatting, so adding `digits` or `list_item_end` to a pack
    switches it on. The [playbook](../playbook-new-genre.md) asks for the same 90% check first.
- **Genre data is not shown to add anything** to the plain rewrite: owner 51.7 [35.0, 68.3].
  Someone who turns the rewrite on can use either.

## Consequences
- **With no genre, nothing changes.** Every committed `full` result stays comparable.
- An explicit `features` list and the machine translators are never changed.
  `genre_defaults: false` in the API runs a mode exactly as defined.
- **`eval` never applies the default,** so a baseline cannot quietly contain what a variant is
  meant to measure. To evaluate what a user gets, add `locale_formatting` to the feature set.
- A named mode with a genre the target language has no entry for now warns about the missing
  entry, not that the genre has no effect.
- **Document translation cannot name a genre yet** (`translate-document`, `POST
  /translate/document`, the UI), so it does not get the default.
- Reopen the rewrite question with an independent native reviewer and a larger sample, or
  after a change that makes the rewrite cheaper or better.
