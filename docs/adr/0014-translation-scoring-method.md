# ADR 0014 — A layered, fixed-weight scorecard that only measures

**Status:** accepted · 2026-11-27

## Context
Parlance could translate and measure its own output (eval, terminology QA, the fact
check, the MQM critic), but it could not score a translation **someone else made**:
a vendor's, a colleague's, another engine's. PAR-188 adds that: source + translation
(+ optional reference, + optional glossary) in, a scorecard per segment and per document
out, through `POST /score`. Naturalness work (PAR-217) and quality tuning (PAR-198) are
built on it, so it must stay a fixed ruler: it never tunes, optimises or changes a
prompt, model, weight or translation.

## Decision
**Four layers, each `None` with a reason when it does not run, never 0.**

| Layer | What | Built on |
|---|---|---|
| L1 hard gates | facts (numbers, amounts, %, currency, IDs, dates incl. BE = CE + 543), negation, identifiers (clause references, Latin-script names in th/ja sources), omission, format (placeholders, tags, links, tables, code). Deterministic; a failure is critical. | `fact_check` (PAR-156), `LanguageProfile.negations` and `find_references` (new), the aligner |
| L2 terminology | glossary adherence (correct ÷ expected terms) per segment and document; consistency (share of repeated terms rendered one way) per document. Expected terms are the request's labels when it has them (an eval item), located in each segment by exact match against the whole glossary (a label found in no segment is not counted, with a warning), else the glossary terms found in the source (PAR-225) | `TerminologyChecker`, `check_terms_detailed`, `glossary/consistency.py` (shared with PAR-176) |
| L3 metric | COMET `wmt22-comet-da` with a reference, COMET-QE `wmt20-comet-qe-da` (Apache-2.0) without; chrF reported whenever there is a reference | `eval/metrics.py`, optional `comet` extra |
| L4 MQM | `critique.v2`: accuracy, terminology, fluency, style, locale; minor 1, major 5, critical 25; MQM = max(0, 100 − penalty × 100 ÷ target words); `translationese` subtype counted on its own | `MqmCritic` (PAR-164) |

**Segments are aligned, not assumed.** A translation from outside has no `[n]`
numbering, so its sentences are aligned to the source's by a Gale–Church style dynamic
program (`scoring/alignment.py`): 1:1, 1:0, 0:1, 2:2 and n:1 / 1:n up to 6 (Thai crfcut
over-splits long clauses), length scaled by `relative_length`, fact keys as anchors,
paragraphs as hard anchors. A 1:0 bead is only an omission *candidate*: the omission
gate fails it when a short paragraph or document, or a lost fact, confirms it, so a
splitting artefact cannot cap a correct document at 0.

**Aggregation is a fixed rule** (`scoring/aggregate.py`):

- segment overall = Σ wᵢ·sᵢ ÷ Σ wᵢ over the layers that ran, with `scoring_weights`
  MQM 0.5, terminology 0.3, metric 0.2. A missing layer's weight is spread over the
  present ones in proportion; no layer at all gives `None`;
- document overall = the source-word-weighted mean of the segment scores. The document's
  terminology field adds consistency (`scoring_terminology_weights` 0.7 / 0.3), but
  consistency **does not enter the overall score**, which averages segments;
- any failed critical gate caps the segment, and the document, at `scoring_critical_cap`
  (default 0).

The weights are config defaults with validators for their keys; nothing in the code
changes them. Changing one is a decision for a new ADR, after a measurement.

**No customer text is stored.** `scorecard` and `scorecard_error` (migration 0005) hold
scores, gate flags, model names, tokens, cost and error metadata (segment, layer,
category, subtype, severity). Spans, explanations and evidence text are only in the
response. `tests/unit/test_scorecard_tables.py` fails on a `Text` column.

## Measured on the public references (not tuning)
The gates and aligner were run on every reference pair of v0.2 (en↔th), ja-v0.1 and
vi-v0.1, which are correct translations by construction:

- the aligner gives 2 omission candidates in 655 Thai source sentences, none elsewhere;
- at most 4 of 347 pairs per direction fail any gate (1 of 311 en→th, 2 of 311 th→en).
  The negation gate alone failed 34 of 311 th→en pairs before translations were allowed
  to render a negation with a `weak` word ("fails to", "at least" for ไม่น้อยกว่า) and
  to move it to a neighbouring sentence.

The v0.2 references are LLM-reviewed, not native-reviewed, and ja-v0.1 and vi-v0.1 are
unreviewed. One paid live check (`-m live_llm`) showed critique.v2 marking 6
translationese errors in a literal th→en translation and none in a natural one.

## Consequences
- Reference-based metrics favour literal output: a natural translation can score lower
  on L3. L3 alone is not a fluency measure; L4's translationese count is.
- Known gaps, recorded rather than patched: names are checked for Thai and Japanese
  sources only (in English or Vietnamese a capitalised word may just start a sentence);
  a negation dropped from a sentence that keeps a bound word (ไม่เกิน, "up to") passes
  the gate, and L4 is expected to report it; COMET-QE wmt20 scores are unbounded and
  clamped to 0–100.
- CometKiwi is not used: CC BY-NC-SA (non-commercial) and gated (PAR-65).
- The critic is called once per request, so a score costs one critic call; each text is
  capped at `MAX_SCORE_CHARS` (20,000 characters).
- Out of scope here: tuning prompts, models or weights; calibrating the judge against
  human ratings; baselines; CI regression gates; a golden dataset; review routing.
