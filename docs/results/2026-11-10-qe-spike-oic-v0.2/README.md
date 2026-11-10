# Quality estimate spike: LLM judge vs COMET-QE (PAR-65)

Can a reference-free quality estimate tell a reviewer which segments need a human?
This spike compares an LLM judge with a COMET-QE model on the outputs of a real run,
then picks one to build behind `PARLANCE_QUALITY_ESTIMATE` (off by default).

> v0.2 references and term labels were reviewed by an LLM, not by a native
> speaker (PAR-21). Treat "bad" below as "far from an LLM-reviewed reference".

## Setup

- **Sample:** the 150-item M subset of public test set v0.2
  (`data/public/v0.2/test_set.m.jsonl`, 75 en→th, 75 th→en).
- **Translations scored:** the `full` mode outputs of the v0.2 baseline run
  (2026-11-07, `anthropic/claude-sonnet-5-5`, prompt `translate.v1@8efe4b52`,
  git `58f8786`). No new translations were made.
- **LLM judge:** `prompts/judge.v1.md` through `parlance.quality.llm_judge`, one call
  per item, 0–100 with a short reason. Run with Haiku 5.5 (a different model from the
  translator) and, for comparison, Sonnet 5.5 (the translator itself, so it may favour
  its own output).
- **COMET-QE:** `Unbabel/wmt20-comet-qe-da` (reference-free, Apache-2.0), CPU,
  `unbabel-comet` 2.2 in a separate virtual environment.
- **Targets:** sentence chrF and reference COMET (`Unbabel/wmt22-comet-da`) of each
  output against its reference. "Bad" = the bottom 20% (30 items) by chrF (≤ 62.1) or by
  reference COMET (≤ 0.869). These two agree only partly (Spearman 0.66).

Per-item scores and the judges' reasons are in `scores.jsonl`.

## Results

| Estimator | Spearman vs chrF | Spearman vs ref. COMET | AUC, bad by chrF | AUC, bad by COMET | Bad caught when flagging the lowest 20%: chrF / COMET |
|---|---|---|---|---|---|
| LLM judge, Haiku 5.5 | 0.26 | 0.34 | 0.60 | 0.61 | 27% / 23% |
| LLM judge, Sonnet 5.5 (= translator) | 0.32 | 0.38 | 0.55 | 0.62 | 10% / 23% |
| COMET-QE `wmt20-comet-qe-da` | 0.25 | 0.49 | 0.53 | 0.80 | 13% / 47% |

AUC 0.5 is chance. The "lowest 20%" column flags the 30 lowest-scored items and counts
how many of the 30 bad items are among them.

| | LLM judge (Haiku 5.5) | LLM judge (Sonnet 5.5) | COMET-QE wmt20 | CometKiwi (`wmt22-cometkiwi-da`) |
|---|---|---|---|---|
| Cost per 1,000 items | $0.24 | $3.15 | no API cost; CPU or GPU time | – (not run) |
| Latency | median 1.9 s, p90 3.2 s per call | median 1.9 s, p90 3.7 s | not timed separately; reference COMET, the same XLM-R large encoder, took 0.42 s per pair on this laptop's CPU | – |
| Licence | API terms | API terms | Apache-2.0 | CC BY-NC-SA 4.0 (non-commercial) and gated on Hugging Face |
| Install | core (LiteLLM) | core | torch, ~2 GB; on Windows also needed `setuptools<80` (`pkg_resources`) | same as COMET-QE |
| Says why | yes, a short reason | yes | no, a number only | no |

## Findings

- **No estimator is a strong predictor on this set.** The outputs are good (median
  sentence chrF 73.4, reference COMET 0.91), so "bad" is a narrow band, and chrF and COMET disagree
  on which items are in it. Correlations are weak (0.25–0.49).
- **COMET-QE agrees best with reference COMET (AUC 0.80), but not with chrF (0.53).**
  Both COMET models share the same kind of multilingual encoder, so part of that agreement
  may be shared bias rather than better quality detection.
- **The Haiku judge is slightly better than chance on both definitions (0.60/0.61),**
  and its lowest-scored items have real, named problems that chrF scores as acceptable:
  added content ("new company formed from the amalgamation"), a duplicated fragment, a
  clause cut off mid-sentence, a narrowed legal term ("government securities" → bonds).
  Its scores are coarse (20 distinct values; most between 0.80 and 0.95).
- **The judge marking its own translations (Sonnet) does no better** and costs 13× more,
  so the judge should be a different, cheaper model.
- Haiku wrote more than asked (on average 359 output tokens for one "[n] score | reason"
  line per item). Parsing still found every score (0 missing of 150).

## Decision

Build the **LLM judge** (`parlance.quality.llm_judge.LLMJudgeEstimator`), with
`PARLANCE_JUDGE_MODEL` set to a model other than the translator (Haiku 5.5 here):

- it keeps the core torch-free and needs no new dependency;
- it gives the reviewer a reason with each low score, which a "needs review" flag needs;
- CometKiwi, the stronger COMET-QE model, is non-commercial, which rules it out for an
  insurer; the Apache-2.0 wmt20 model is older and did no better against chrF.

The `QualityEstimator` protocol (`parlance.quality.estimator`) leaves room for a
COMET-QE estimator in an optional extra later. PAR-67 measures whether the judge helps
the needs-review flag on the full v0.2 set.
