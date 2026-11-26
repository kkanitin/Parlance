# ADR 0013 — A `document` mode for document-level context; `full` stays as it is

**Status:** accepted · 2026-11-26

## Context
Before PAR-155, each segment was translated with at most one short `context_before`
string: the heading path and the previous block's source text. PAR-155 added three
features that give the model what a human translator would have:

- **`summary`:** one call per document and direction writes a brief of the document's
  purpose, parties and register.
- **`defined_terms`:** the terms the document defines (`"X" means`, `“X”
  หมายความว่า`, `「X」とは`, …) are found per language profile. Each gets one
  rendering: the glossary's when it has the term, otherwise one the model proposes.
- **`window`:** the neighbouring segments' source text, plus the model's own
  translations of the segments before. This means one document's segments are
  translated one after another.

All three use a new template, `translate.v2`. It puts the part that stays the same for
a whole document first, in the system message, so a prompt cache can reuse it.
`stable_prefix` switches to v2 with no new section, so the reordering can be measured
on its own. `translate.v1` is unchanged.

The target was committed before measuring (`docs/results.md`, commit `70a95f9`). A
feature is recommended if, against `full+stable_prefix`, it gives:

- Δ chrF ≥ +1.0, significant after Holm correction, in one direction; or a 10-point
  rise in term consistency;
- no significant chrF drop in any direction;
- at most 1.5× the cost per segment.

## Measurement
Sonnet 5.5 on the full `oic-insurance-acts@0.2` (en↔th) and `jlt-insurance-acts@0.1`
(en↔ja) test sets, window size 2. The runs cost $41.70
([write-up](../results/2026-11-26-document-context-oic-v0.2/README.md)).

| Feature | en→th | th→en | en→ja | ja→en | Cost vs baseline |
|---|---|---|---|---|---|
| `translate.v2` alone (vs v1) | +1.5 | −0.1 | +0.8 | +0.1 | 1.0× |
| `summary` | +0.6* | +0.8* | +2.6* | +0.4 | 1.11–1.34× |
| `window` | +0.6* | +0.2 | +5.0* | +1.2* | 1.25–1.48× |
| `defined_terms` | −0.4 | +0.6* | +2.3* | −0.7 (p 0.06) | 1.16–1.29× |
| all three | −0.6 | +1.2* | +4.9* | +0.5 | 1.52–2.01× (1.23–1.44× cached) |

The figures are Δ chrF; * = significant after Holm correction.

- Term accuracy is 99–100% everywhere.
- Term consistency is 65–96%, across 23–28 repeated terms per direction. No variant
  moved it by 10 points.
- With all three features on, the prompt cache cut cost per segment by 19–34%.

**Confirmation of `document` itself** (`full` + `summary` + `window`, prompt cache on,
measured against `full+stable_prefix` in the same run; $12.10):

| | en→th | th→en | en→ja | ja→en |
|---|---|---|---|---|
| Δ chrF vs `full+stable_prefix` | +0.7* | +1.4* | +6.1* | +1.3* |
| Δ chrF vs `full` | +0.7* | +1.2* | +5.4* | +1.4* |
| Cost per segment vs `full+stable_prefix` | 1.38× | **1.70×** | 1.39× | **1.71×** |
| Cached input | 0% | 0% | 0% | 0% |

- Every direction improves significantly, and term accuracy stays at 100%.
- The cost goes over the 1.5× limit in the two into-English directions.
- Nothing was read from the cache. Without the defined terms, the stable prefix
  (instructions, domain, register, summary) is under the 512-token minimum. The
  all-three variant cached because its defined terms add about 150 tokens.
- In absolute terms, th→en is $4.29 per 1k segments, against $2.52.

The caveats:

- The v0.2 references are LLM-reviewed, not native-reviewed, and ja-v0.1 is unreviewed.
- Each test set is one document per direction.
- Run-to-run noise is about 1 chrF on v0.2 en→th.

## Decision
- **A new named mode, `document` = `full` + `summary` + `window`.** Each of the two
  features met the target on its own. Measured as a pair, it improves chrF
  significantly in all four directions, by +0.7 to +6.1, with no drop.
  - **It goes over the pre-set cost limit into English: 1.70× th→en and 1.71× ja→en,
    against 1.5×.** It is kept as the default anyway. The gain is significant in every
    direction, larger than any single feature's into English, and it costs about $2 more
    per 1k segments. This is a deliberate exception to the target, recorded here, not a
    pass.
  - It is the default for `parlance translate-document`, `POST /translate/document`
    and the UI document page.
  - Those are the places where a whole, ordered document is available, which is
    where the gain was measured.
- **`full` stays as it was:** `translate.v1` with the five features `domain`,
  `glossary`, `register`, `context` and `memory`. Putting `summary` and `window` in
  `full` instead would have cost three things:
  - Every `full` eval (ablation, `@model` comparisons, refine, local models) would run
    one item at a time per direction, because of the window: roughly 10× slower.
  - `full` would mean something else on test sets with no document order (FLEURS) and
    on fixed subsets, where the window has no neighbours. Nothing was measured there.
  - A single-text request (CLI `translate`, `POST /translate`, the UI translate page)
    has no document around it, so `full` would have quietly been
    `full+stable_prefix`.
- **`defined_terms` stays opt-in.** It met the target on en→ja (+2.3*), but ja→en was
  −0.7 [−1.2, −0.1]. That is not significant after Holm (p 0.06), but it is close, and
  it came with three times the extra-text outputs. Ask for it with
  `--features …,defined_terms`, or the document page's checkbox.
- **Prompt caching is on by default** (`PARLANCE_PROMPT_CACHE=true`; see the amendment
  to ADR 0008).
  - It applies only to Anthropic models.
  - A system message under the cache minimum is simply not cached. That includes every
    `translate.v1` prompt and, as measured, the `document` mode's prefix on these test
    sets.
  - The cache does help once `defined_terms` is added: −19% to −34% cost per segment.

## Consequences
- Every committed `full` result is `translate.v1` with the five features, including
  everything dated before 2026-11-26, and it stays comparable. A run's manifest lists
  the exact flags (`feature_sets`) and the template.
- Document translation in its default mode now does three new things:
  - makes one extra call per document (about $0.01–0.02);
  - costs 1.38–1.71× as much per block, as measured; the prompt cache does not reduce
    this;
  - translates blocks one at a time, so `--concurrency` has no effect. A long document
    takes about one model latency per block.

  `--mode full` gives back the parallel, cheaper behaviour.
- The README translations (`parlance translate-readme`) stay on `full`. Changing them
  would re-translate every page.
- The eval runs `document` like any other mode. Like an explicit `window` feature set,
  it is refused on fixed subsets and on test sets of unrelated sentences.
- To bring the cost under 1.5×, make the stable prefix cacheable. Two options:
  - include `defined_terms`, which measured 1.23–1.44× with the cache, though ja→en
    dipped;
  - lengthen the summary.

  Either needs a new measurement.
- Re-measure on a native-reviewed test set, or on more documents per test set.
  - The consistency metric has little room to move on one document with about 25
    repeated terms.
  - Thai gains (+0.6 to +0.8 chrF) are within about one point of run-to-run noise.
