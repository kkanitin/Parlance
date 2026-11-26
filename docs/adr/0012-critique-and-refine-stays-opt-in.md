# ADR 0012 — Critique and refine stays an opt-in feature, off by default

**Status:** accepted · 2026-11-26

## Context
PAR-154 added an optional second pass. An MQM critic, a different model from the
translator (Opus 5.5 by default), annotates the draft's errors as structured JSON:
accuracy, terminology, fluency and style, each with a severity. The translator then
fixes only the flagged spans, and every other segment keeps its draft unchanged. The
pipeline re-runs the term check, fact check, output check and needs-review decision
on the final text. A `refine_scope` setting picks what goes to the critic: `all`
segments, or only those the needs-review flag picks (`needs_review`).

The open question was whether this is worth its cost, as a default or at all. The bar
was committed to `docs/results.md` before measuring (commit `4190723`). Go (keep it
opt-in) needs Δ chrF ≥ +1.0, significant after Holm correction, in at least one
direction, with no significant drop in either and ≤ 5× the cost per segment. Making it
the default would need the `needs_review` scope to meet the same bar at ≤ 2× cost.

## Measurement
Public test set v0.2, all 622 items, `full` on Sonnet 5.5 against the same features
plus `refine`. There were two runs, each paired within itself
([write-up](../results/2026-11-26-refine-oic-v0.2/README.md)):

| Scope | Δ chrF en→th | Δ chrF th→en | Cost / segment vs `full` |
|---|---|---|---|
| `all` | +0.6 [−0.6, +2.5] | +0.2 [−0.2, +0.5] | 3.0× / 4.2× |
| `needs_review` (Haiku judge, threshold 0.85) | −0.1 [−0.7, +0.4] | +0.2 [−0.1, +0.6] | 1.5× / 2.03× (vs `full` with the judge) |

No difference is significant, and term accuracy is 100% everywhere. The critic flags
few segments of Sonnet's `full` drafts, and the refiner changes 3–7% of them. On the
changed items, sentence chrF rises about twice as often as it falls, but the gain is
too diluted to show at corpus level. Losses come from two places:

- segment boundaries: the critic sees one segment at a time and calls text added that
  the next segment explains;
- fixes that follow the source but not the LLM-reviewed reference.

v0.2 was reviewed by an LLM, not a native speaker, so differences under about one chrF
point say little either way.

## Decision
- **No-go for a default.** `refine` stays a feature flag that no mode includes, so
  `full` and every committed baseline are unchanged. Turn it on per request
  (`--features …,refine`, `features` in the API) and measure it with `eval`, which
  compares each refine variant with the same set without it.
- **The code stays.** It works end to end, it is traced (PAR-167), and the eval can
  measure it (PAR-168). A domain with weaker drafts, a weaker translator, or human
  references could give a different answer, and the same two commands re-measure it.
- **Default scope stays `all`**, the simpler and more predictable of the two. With a
  quality estimate on and a raised threshold, `needs_review` costs half as much and did
  no worse here.

## Consequences
- No cost or latency change for anyone who does not ask for `refine`.
- Re-measure before promoting it: on a native-reviewed test set, on a translator that
  is cheaper than the critic, or after giving the critic neighbouring segments as
  context (the main source of its wrong flags here).
