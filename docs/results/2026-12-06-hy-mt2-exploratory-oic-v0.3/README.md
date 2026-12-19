# Exploratory: Hy-MT2-7B as a local translator on the v0.3 tuning set

An early read for model selection (PAR-209, epic PAR-198): Tencent's translation model
Hy-MT2-7B, run locally on Ollama in `plain` and `full`. It is scored with the same
scorecard as the [tuning baseline](../2026-11-28-tuning-baseline-oic-v0.3/README.md) and
paired item by item with Sonnet 5.5 in the same mode.

> **Exploratory, not the PAR-209 result.** PAR-209 compares models on the configuration
> tuned in rounds 1–3 (PAR-206 to PAR-208). This run uses the untuned configuration of
> the baseline, so it shows where a local translation model starts, not which model
> wins.
>
> The v0.3 references were reviewed by an LLM, not a native speaker (PAR-21, PAR-200),
> and the set is **statute text only** (Thai insurance acts). The L4 numbers come from an
> LLM critic that has not been calibrated against a human reviewer yet (PAR-205). Read
> them as provisional. With 50 items per direction, one item is about 2 points.
>
> **Calibrated later (PAR-205, 2026-12-19): Advisory.** Read L4 differences as a hint only ([result](../2026-12-06-judge-calibration-oic-v0.3/README.md#result)).

## Setup

- **Test set:** `oic-insurance-acts@0.3` tuning set (`test_set.tuning.jsonl`, sha256
  `dd5caa26…`), 100 items, 50 en→th and 50 th→en. The held-out set was **not** run.
- **Glossary and memory:** as in the baseline (glossary v2, 57 terms; v0.3 translation
  memory, hashing embedder, limit 3, min score 0.5).
- **Model:** `ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M`. This is Tencent's 4-bit
  GGUF: 7.5B parameters, digest `c98ad63514f7`. Ollama loaded it with a 4,096-token
  context; the longest prompt in the smoke test was 268 tokens.
- **Prompt:** `translate.v1@8efe4b52`, the same as the baseline. Nothing was changed
  for this model.
- **Variants:** `plain@…` (no context) and `full@…` (domain, glossary, register, context
  and translation memory).
- **Compared with:** `plain` and `full` on Sonnet 5.5 from baseline run
  `20261128T030631Z`. Sonnet was not run again.
- **Scoring:** `eval-score` with the baseline's settings:
  - L1 gates.
  - L2 against glossary v2 on the v0.3 labels.
  - L3 COMET `Unbabel/wmt22-comet-da` with the reference.
  - L4 MQM from an Opus 5.5 critic (`critique.v2@675b0386`), run 3 times per item and
    averaged.
  - Weights 0.5 MQM, 0.3 terminology and 0.2 metric. The rates are per 500 English-side
    words.
- **Hardware and runtime:**
  - Intel Core i5-14500, 32 GB RAM, NVIDIA RTX 3070 8 GB (driver 621.40), Windows 11.
  - Ollama 0.40.21 and LiteLLM 1.108.1.
  - One request at a time (`--concurrency 1`), with a 300 s timeout and 1 retry.
- **Recorded:** in Postgres (`experiments record`), as
  `20261206T022721Z:plain@…` and `20261206T022721Z:full@…`.
- **Run time:** the 200 translations took 9.5 minutes (02:27:21 to 02:36:46 UTC).
- **Spend:** $7.39, all of it for the critic:
  - `full@`: $1.96 en→th and $1.66 th→en.
  - `plain@`: $2.15 en→th and $1.62 th→en.

  Translation has no API fee. It shows as "not priced" because no GPU cost was
  configured (see [Cost](../../local-llm.md#cost)).

Reproduce:

```bash
uv run parlance eval --set data/public/v0.3/test_set.tuning.jsonl \
  --modes "plain@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M,full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M" \
  --glossary-csv data/public/v0.3/glossary.csv \
  --memory-file data/public/v0.3/translation_memory.csv --concurrency 1
uv run --extra comet parlance eval-score runs/<id> --judge-repeats 3 --concurrency 6
uv run --extra comet parlance eval-compare runs/20261128T030631Z runs/<id> \
  --variant-a full --variant-b "full@ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M"
uv run parlance experiments record runs/<id>
```

The eval step needs `PARLANCE_LLM_TIMEOUT_SECONDS=300` and `PARLANCE_LLM_NUM_RETRIES=1`.

## Scorecard

Sonnet rows are from the baseline. The Hy-MT2 rows come from this run.

| Pair | Variant | L1 failed | Adherence | Consistency | COMET | MQM | Major /500w | Minor /500w | Overall |
|---|---|---|---|---|---|---|---|---|---|
| en→th | plain (Sonnet) | 0 | 87.7 | 80.0 | 92.0 | 91.1 | 3.05 | 4.55 | 89.5 |
| en→th | plain@Hy-MT2 | 0 | 73.7 | 48.0 | 88.7 | 74.7 | 11.50 | 15.01 | 77.0 |
| en→th | full (Sonnet) | 0 | 92.7 | 96.0 | 92.5 | 95.1 | 1.75 | 3.51 | 93.3 |
| en→th | **full@Hy-MT2** | 0 | **97.6** | **100.0** | 90.0 | 86.1 | 5.00 | 14.36 | 89.7 |
| th→en | plain (Sonnet) | 1 | 78.7 | 60.0 | 87.0 | 96.9 | 1.06 | 3.35 | 87.8 |
| th→en | plain@Hy-MT2 | 2 | 67.5 | 37.1 | 85.3 | 88.1 | 5.41 | 10.55 | 78.4 |
| th→en | full (Sonnet) | 1 | 95.7 | 100.0 | 87.4 | 97.4 | 0.78 | 8.54 | 93.0 |
| th→en | **full@Hy-MT2** | **0** | 94.1 | 94.3 | 85.9 | 88.0 | 4.58 | 13.34 | 89.3 |

**How much the judge varies.** Across the 3 critic calls, the mean per-item standard
deviation of MQM is 2.9 (en→th) and 3.8 (th→en) points for `full@Hy-MT2`, and 5.8 and
1.8 for `plain@Hy-MT2`. Sonnet's spread in the baseline was 0.8–1.4. Overall varies by
1.0–3.2.

**Translation output** (from `summary.md`):

| Pair | Variant | chrF | Numbering failures | Extra text | Avg latency |
|---|---|---|---|---|---|
| en→th | plain@Hy-MT2 | 58.3 | 2 (4%) | 0 | 4.0 s |
| en→th | full@Hy-MT2 | 65.2 | 1 (2%) | 0 | 4.1 s |
| th→en | plain@Hy-MT2 | 60.7 | 1 (2%) | 0 | 1.6 s |
| th→en | full@Hy-MT2 | 63.4 | 0 | 1 (2%) | 1.6 s |

There were no errors in 200 calls. Sonnet `full` had chrF 77.8 en→th in the baseline.

## Targets per direction (`full@Hy-MT2`)

These are the PAR-198 starting targets from
[`docs/results.md`](../../results.md#tuning-baseline-google-deepl-plain-llm-and-parlance-on-the-tuning-set).

| Target | en→th | Met | th→en | Met |
|---|---|---|---|---|
| L1 failed items: 0 | 0 | yes | 0 | yes |
| L2 adherence ≥ 95% | 97.6 | yes | 94.1 | no (−0.9) |
| L2 consistency ≥ 95% | 100.0 | yes | 94.3 | no (−0.7) |
| MQM major ≤ 1.0 /500w | 5.00 | no (+4.00) | 4.58 | no (+3.58) |
| MQM minor ≤ 5 /500w | 14.36 | no (+9.36) | 13.34 | no (+8.34) |
| COMET ≥ best external | 90.0 vs 89.5 | yes (+0.5) | 85.9 vs 85.6 | yes (+0.3) |

It meets 4 of 6 targets en→th and 2 of 6 th→en. Sonnet `full` meets 4 of 6 in each
direction. Both models miss on the MQM error rates, and Hy-MT2 misses by much more.

## Paired differences against Sonnet

Δ is Hy-MT2 minus Sonnet in the same mode, on the same 50 items per direction, with a
95% paired bootstrap interval (`compare-sonnet-hy-mt2-<mode>.json`). `*` means p < 0.05.

| Pair | Mode | Δ adherence | Δ COMET | Δ MQM | Δ major /500w | Δ minor /500w | Δ overall |
|---|---|---|---|---|---|---|---|
| en→th | full | +4.9 [+0.4, +10.4] | −2.5 [−3.8, −1.3] * | −9.0 * | +3.25 * | +10.85 * | −3.6 [−7.0, −0.3] * |
| th→en | full | −1.6 [−3.7, +0.0] | −1.4 [−2.3, −0.7] * | −9.4 * | +3.79 * | +4.80 * | −3.7 [−7.5, +1.1] |
| en→th | plain | −14.0 * | −3.3 [−4.5, −2.3] * | −16.4 * | +8.45 * | +10.46 * | −12.5 * |
| th→en | plain | −11.2 * | −1.7 [−2.7, −0.8] * | −8.9 * | +4.35 * | +7.20 * | −9.4 * |

`eval-compare` labels the COMET differences in `full` as "noise", because they are below
its 3-point threshold. Their intervals exclude 0 all the same.

## Reading it

- **Hy-MT2 follows the glossary and the context, but its translations have far more
  errors than Sonnet's.**
  - With `full`, its en→th adherence of 97.6 is the best of any variant so far and
    above the 95% target. The difference from Sonnet, +4.9, is not significant
    (p = 0.13).
  - The MQM critic finds about 3 to 4 more major errors per 500 words than in Sonnet
    `full`, and 5 to 11 more minor ones. Overall is about 3.6 points lower.
- **Context helps it more than it helps Sonnet.** `full@` is +24 adherence points over
  `plain@` en→th, +27 th→en, and +12.7 and +10.9 overall. For Sonnet the gains are +5 and +17
  adherence, and +4 and +5 overall. Without context it is far behind Sonnet: −12.5 and
  −9.4 overall.
- **Its errors are in meaning, not format.**
  - **Format:** 1 of 100 `full` outputs lost its `[n]` numbering, and 1 was flagged for
    extra text.
  - **Meaning:** the smoke items show the kind of error.
    - "Minister" (รัฐมนตรี) became "Ministry" (กระทรวง).
    - In `plain`, "Section" (มาตรา) became "Chapter" (หมวด).
    - "(1992)" was added after a BE year where the source has none.
- **Against the external systems,** `full@Hy-MT2` scores higher overall than Google
  (78.5 and 84.6) and DeepL (82.1 and 81.5). Its major-error rate is lower than theirs
  en→th (5.00 against 7.34 and 8.51) and about the same th→en (4.58 against 4.46 and
  4.52). This uses the baseline's numbers, not a paired comparison.
- **L1 and the PAR-206 item.** `full@Hy-MT2` has no L1 failures. On
  `life-act-s124-th-en`, the item where Sonnet `full` fails the facts gate, it converted
  BE 2510 to "April 14, 1967". The unconverted-date check does not flag that. The same
  output also has a meaning error: "date of termination of this Act" for "date of
  cessation of use".

  `plain@Hy-MT2` fails two th→en items. `life-act-s13` fails the facts and identifiers
  gates, and `life-act-s23` fails the facts gate.
- **Speed and cost.** At 1.6–4.1 s per item on an 8 GB consumer GPU, it is fast enough
  for interactive use. It has no API fee, but no hardware cost basis is set yet, so the
  "cost per 1k segments" comparison PAR-209 asks for is still open.

**For PAR-209:** Hy-MT2-7B is a candidate to keep, as the local model. It is weak on
errors but strong on terminology. Re-run it on the configuration tuned in rounds 1–3. A
tuned prompt may not suit a model trained for translation only, so check its numbering
and extra-text counts again then.

## Files

- **The eval run:** `manifest.json`, `summary.md` and `comparisons.json`. The
  comparisons inside the run are chrF and term accuracy, `full@` against `plain@`.
- **The scorecard:** `scorecard.json` holds the configuration and a summary per
  variant and direction. `scorecards.jsonl` has one row per item and variant. Both hold
  scores only, no text.
- **The paired comparisons:** `compare-sonnet-hy-mt2-full.json` and
  `compare-sonnet-hy-mt2-plain.json` are `eval-compare` output, Hy-MT2 minus Sonnet in
  each mode.
- **Not committed:** the outputs are in the git-ignored run folder
  `runs/20261206T022721Z`.
