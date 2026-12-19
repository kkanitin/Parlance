# Model selection: Sonnet 5.5 vs Hy-MT2-7B on the tuned configuration (PAR-209)

PAR-209 (epic PAR-198) chooses the translator model on evidence: the cheapest model that
meets every target in both directions. Every candidate runs the configuration tuned in
rounds 1–3, and the critic and the scorecard settings stay fixed, so only the translator
changes.

> The v0.3 references were reviewed by an LLM, not a native speaker (PAR-21, PAR-200),
> and the set is **statute text only** (Thai insurance acts). **The L4 numbers come from an
> LLM critic that has not been calibrated against a human reviewer** (Opus 5.5,
> `critique.v2@675b0386`). That calibration is PAR-205, still to do. With 50 items per
> direction, one item is about 2 points.
>
> **Calibrated later (PAR-205, 2026-12-19): Advisory.** Read L4 differences as a hint only ([result](../2026-12-06-judge-calibration-oic-v0.3/README.md#result)).

## Result

**No model meets every target as scored. Sonnet 5.5 is chosen.** It misses two targets,
and both misses are known scorer artefacts, not translation errors:

- **en→th major errors**, 1.36 and 2.73 per 500 words as scored. These come from
  PAR-226, the moved-clause artefact. On round 3's single-pass estimate without it, both
  runs give **0.19**, under the target and the stretch.
- **th→en consistency**, 94.3 against ≥ 95. This is one term: in s87, Sonnet writes "Fund
  Management Committee", which is the reference's wording. The checker doesn't count it
  as a rendering of the glossary's "commission". It is the same case as in round 3.

**Hy-MT2-7B misses 3 targets in each direction** (en→th: L1, major and minor errors;
th→en: consistency, major and minor errors). These are real errors, not scorer
artefacts. Its major and minor error rates are 4 to 5 times Sonnet's, both directions are
significantly worse on MQM and overall, and it has an L1 failure en→th.

**What this doesn't show.** Sonnet is the better of the two candidates that were run.
**Haiku 5.5 was not run, by the owner's choice**, so this is **not** evidence that Sonnet
is the *cheapest* model that meets the targets. Haiku is the open candidate for PAR-213.
The defaults are unchanged: the `full` mode stays on `translate.v1`, and the document
template stays `translate.v2`. Changing them is a separate step, and it would move every
existing `full` baseline and the accepted run of the regression gate.

**Recommended configuration** for the next milestone runs (PAR-212):

- **Model:** Sonnet 5.5 at temperature 0.
- **Prompt:** `full` + `stable_prefix` on `translate.v3`, set with
  `PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`.
- **Locale:** `--target-locale en-US` for this corpus.

## Targets per model and direction

These are the PAR-198 starting targets. "Best external" is the tuning baseline's best
COMET (en→th DeepL 89.5, th→en Google 85.6). Two values are runs 1 and 2. 95 of
Hy-MT2's 100 translations were identical in both runs (see Setup), so its two values
differ almost only by the judge.

| Target | Sonnet en→th | Met | Hy-MT2 en→th | Met |
|---|---|---|---|---|
| L1 failed items: 0 | 0 / 0 | yes | 1 / 1 (s91) | **no** |
| L2 adherence ≥ 95, on the labels | 98 / 98 (scorer: 92.7) | yes | 98 / 98 (scorer: 96.1) | yes |
| L2 consistency ≥ 95 | 96.0 / 96.0 | yes | 96.0 / 96.0 | yes |
| Major ≤ 1.0 /500w, as scored | 1.36 / 2.73 | **no** (PAR-226) | 4.68 / 4.94 | **no** |
| Major ≤ 1.0 /500w, artefact estimate | 0.19 / 0.19 | yes (stretch too) | ≥ 4.09 / ≥ 4.48 | **no** |
| Minor ≤ 5 /500w | 2.34 / 2.34 | yes | 12.41 / 12.15 | **no** |
| COMET ≥ best external (89.5) | 92.4 / 92.5 | yes | 90.0 / 90.0 | yes (+0.5) |

| Target | Sonnet th→en | Met | Hy-MT2 th→en | Met |
|---|---|---|---|---|
| L1 failed items: 0 | 0 / 0 | yes | 0 / 0 | yes |
| L2 adherence ≥ 95, on the labels | 99 / 98 (scorer: 94.6 / 94.4) | yes | 95.2 / 95.2 (scorer: 93.5) | yes, at the line |
| L2 consistency ≥ 95 | 94.3 / 94.3 | **no** (s87, see above) | 91.4 / 91.4 | **no** |
| Major ≤ 1.0 /500w | 0.28 / 0.84 | yes (stretch ≤ 0.5 in run 1) | 4.74 / 5.02 | **no** |
| Minor ≤ 5 /500w | 3.40 / 3.18 | yes | 10.71 / 10.71 | **no** |
| COMET ≥ best external (85.6) | 87.7 / 87.7 | yes | 86.2 / 86.2 | yes (+0.6) |

**L2 adherence is judged on the labels** (the eval's term accuracy), as in rounds 2 and
3. The scorer's own figure re-matches the glossary and undercounts. That is PAR-225, and
its fix is on the unmerged `epic/PAR-188-translation-scoring-method` branch, not on this
one. The PAR-224 facts-gate fix is there too. These runs were therefore scored on the
**same code as round 3** (git `c46888f`), so their numbers compare directly with round
3's.

**Critical errors.** Sonnet has no L1 failure and no MQM critical error in either run,
averaged over 3 critic calls per item. That is the "0 critical errors" stop criterion,
which round 3 did not reach. Hy-MT2 has MQM critical errors on 7 items in run 1 and 9 in
run 2. Most are legal terms rendered wrongly: "liquidator" became "bankrupt person"
(ผู้ล้มละลาย) in s66.1 and s66.3, and "liquidation" became "bankruptcy".

**The s91 L1 failure** (Hy-MT2, en→th). For "Baht 20,000" it writes "ยี่สิบพันบาท", a
word-for-word "twenty thousand". Standard Thai is "สองหมื่นบาท". The value is right, but
the number word is not standard Thai, so the facts gate can't read it as 20,000. The
critic didn't mark it critical. It is a fluency error in a statute, not a wrong amount.

### Re-scored after the scorer fixes (PAR-224, PAR-225)

After this story, the PAR-188 scorer fixes were merged into the epic branch (`e6a639c`).
Both runs were re-scored on copies of their run folders, with the deterministic layers
only (`eval-score --no-critic`, no model call). The committed scorecards are left as they
were.

| Pair | Model | Adherence, scorer before | Adherence, scorer after | L1 failed | Consistency |
|---|---|---|---|---|---|
| en→th | Sonnet 5.5 | 92.7 / 92.7 | **100.0 / 100.0** | 0 / 0 | 96.0 |
| en→th | Hy-MT2-7B | 96.1 / 96.1 | 99.8 / 99.8 | 1 / 1 (s91) | 96.0 |
| th→en | Sonnet 5.5 | 94.6 / 94.4 | **99.0 / 98.8** | 0 / 0 | 94.3 |
| th→en | Hy-MT2-7B | 93.5 / 93.5 | 97.2 / 97.2 | 0 / 0 | 91.4 |

On the fixed scorer, both models meet the adherence target in both directions, as they
already did on the labels. L1 and consistency don't change. **The choice doesn't
change.**

## Scorecards

| Run | Pair | Model | L1 | Adherence (scorer) | Consistency | COMET | MQM | Major /500w | Minor /500w | Overall | chrF |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 `20261206T055709Z` | en→th | Sonnet 5.5 | 0 | 92.7 | 96.0 | 92.4 | 97.3 | 1.36 | 2.34 | 95.0 | 77.6 |
| 1 | en→th | Hy-MT2-7B | 1 | 96.1 | 96.0 | 90.0 | 87.6 | 4.68 | 12.41 | 88.0 | 66.1 |
| 1 | th→en | Sonnet 5.5 | 0 | 94.6 | 94.3 | 87.7 | 99.0 | 0.28 | 3.40 | 95.4 | 70.6 |
| 1 | th→en | Hy-MT2-7B | 0 | 93.5 | 91.4 | 86.2 | 90.1 | 4.74 | 10.71 | 90.2 | 62.4 |
| 2 `20261206T060613Z` | en→th | Sonnet 5.5 | 0 | 92.7 | 96.0 | 92.5 | 96.7 | 2.73 | 2.34 | 94.4 | 77.6 |
| 2 | en→th | Hy-MT2-7B | 1 | 96.1 | 96.0 | 90.0 | 87.2 | 4.94 | 12.15 | 87.7 | 66.1 |
| 2 | th→en | Sonnet 5.5 | 0 | 94.4 | 94.3 | 87.7 | 98.7 | 0.84 | 3.18 | 95.1 | 70.2 |
| 2 | th→en | Hy-MT2-7B | 0 | 93.5 | 91.4 | 86.2 | 89.4 | 5.02 | 10.71 | 89.8 | 62.4 |

**How much the judge varies.** The mean per-item standard deviation of MQM across the 3
critic calls is 0.29 and 1.86 for Sonnet en→th (runs 1 and 2), and 0.43 and 0.20 th→en.
For Hy-MT2 it is 2.46 and 2.90 en→th, and 1.84 and 2.60 th→en. Sonnet's en→th major
rate moves from 1.36 to 2.73 between runs, almost all of it in s66.3, the item most
affected by PAR-226.

## Hy-MT2 against Sonnet, paired

Δ is Hy-MT2 minus Sonnet on the same 50 items per direction in the same run, with a 95%
paired bootstrap interval (`compare-run-<n>-sonnet-vs-hy-mt2.json`). `*` means p < 0.05.

| Pair | Metric | Run 1 | Run 2 |
|---|---|---|---|
| en→th | MQM | −9.7 [−15.2, −5.0] * | −9.6 [−15.2, −4.2] * |
| en→th | Major /500w | +3.31 [+1.56, +5.17] * | +2.21 [−0.06, +4.90] (p 0.068) |
| en→th | Minor /500w | +10.07 [+7.63, +12.34] * | +9.81 [+7.12, +12.53] * |
| en→th | COMET | −2.4 [−3.7, −1.3] | −2.5 [−3.9, −1.3] |
| en→th | Adherence (scorer) | +3.4 [−0.4, +9.1] | +3.4 [−0.4, +9.1] |
| en→th | Overall | −6.9 [−12.8, −2.4] * | −6.8 [−12.4, −1.9] * |
| th→en | MQM | −8.8 [−13.0, −5.8] * | −9.3 [−13.6, −6.2] * |
| th→en | Major /500w | +4.46 [+2.76, +6.48] * | +4.18 [+2.28, +6.34] * |
| th→en | Minor /500w | +7.31 [+4.89, +9.81] * | +7.53 [+5.26, +10.16] * |
| th→en | COMET | −1.5 [−2.2, −0.8] | −1.5 [−2.2, −0.8] |
| th→en | Overall | −5.2 [−7.3, −3.4] * | −5.3 [−7.6, −3.6] * |

- **Hy-MT2 is significantly worse on MQM and overall,** in both directions and in both
  runs. `eval-compare` labels the COMET differences "noise" because they are below its
  3-point threshold, but their intervals exclude 0.
- **Its one advantage is en→th terminology** as the scorer counts it, +3.4, which is not
  significant. On the labels, both models are at 98%.
- **The tuned prompt barely helped it.** Against the exploratory run on the untuned
  `full` (`translate.v1`), its en→th major rate moves from 5.00 to 4.68–4.94, and its
  minor rate from 14.36 to about 12.3. Its th→en major rate is 4.58 there and 4.74–5.02
  here. That exploratory run scored English as en-GB, so th→en minor errors are not
  comparable. Rounds 1–3 tuned the prompt for Sonnet, and that doesn't carry over to a
  7B translation model.
- **Format held.** No numbering failures in 200 Hy-MT2 outputs. There is 1 extra-text
  flag: on s01 it repeats the Act's title sentence in other words. The same item was
  flagged in the smoke check.

## en→th major errors without the PAR-226 artefact

This follows round 3's method. One more critic pass (1 call, not 3) went over each en→th
item whose 3-call mean has a major or critical error. Every serious annotation was then
**read by hand**, with round 3's rule: an "adds text from the previous/next segment"
error plus one omission in the same item is one moved clause, and both errors count as
artefacts. The rate is per 500 English-side words (2,565 en→th).

| Run | Model | Items sent | Serious errors (1 pass) | Moved-clause artefacts | Other | Other /500w |
|---|---|---|---|---|---|---|
| 1 | Sonnet 5.5 | 3 | 7 | 6 (s23, s66.3 ×2) | 1 | **0.19** |
| 2 | Sonnet 5.5 | 5 | 14 | 13 (s66.3 ×5, s87.4, s23) | 1 | **0.19** |
| 1 | Hy-MT2-7B | 19 | 31 | at most 10 | at least 21 | ≥ 4.09 |
| 2 | Hy-MT2-7B | 17 | 31 | at most 8 | at least 23 | ≥ 4.48 |

- **Sonnet's real serious errors.** In run 1, a fluency major on s87.3-intro: the
  exception clause comes after "เมื่อ" and breaks the lead-in to the list. In run 2,
  "securities" narrowed to "bonds" (พันธบัตร) in s27.2-i02.
- **Run 2's s66.3 shows the artefact at its worst.** One boundary shift cascades through
  five units, and each shift is reported as an omission plus an addition. That is 10 of
  the 14 serious errors.
- **For Hy-MT2 the artefact count is an upper bound.** Every error that mentions another
  segment was taken with one omission from the same item. Most of its errors are wrong
  legal terms and omitted clauses that are not in the next unit either.
- The single pass cost $0.83. The annotations hold text and are not committed.

## Cost and speed

Cost per 1,000 items. Latency is the mean per item, with one call at a time.

| Pair | Sonnet 5.5 (API) | Hy-MT2, electricity | Hy-MT2, rental equivalent | Latency Sonnet / Hy-MT2 |
|---|---|---|---|---|
| en→th | $4.78 / $4.84 | about $0.03 | about $0.15 (about $0.07 at $0.064/h) | 2.3–2.5 s / 4.4–4.6 s |
| th→en | $3.44 / $3.40 | about $0.01 | about $0.05 (about $0.02 at $0.064/h) | 2.2 s / 1.5 s |

**How the Hy-MT2 cost was measured.** A separate pass ran Hy-MT2 alone on the same 100
items: same configuration, no scoring, and 95 of 100 outputs identical to run 1's. GPU
board power was logged every 0.5 s (`nvidia-smi power.draw`).

- **Energy.** The pass took 280 s at a mean of 195 W (23 W idle), which is 0.151 Wh per
  item.
- **Split by direction.** The energy is split by mean latency per direction (4.15 s
  en→th, 1.43 s th→en): 0.224 Wh and 0.077 Wh per item.
- **Electricity price.** About $0.12 per kWh: Thailand's household tariff of 3.86 THB/kWh
  (the ERC average for September–December 2026), plus 7% VAT, at 34 THB/USD.
- **Only the GPU is counted.** The CPU and the rest of the machine are not, so the real
  energy is higher. Even several times higher, it stays far below the API price.
- **Rental price.** $0.13 per GPU-hour is the on-demand RTX 3070 rate on RunPod and
  Vast.ai (December 2026). Marketplace capacity is cheaper, about $0.015–0.09.

Hy-MT2 costs about 30× (en→th) to 70× (th→en) less than Sonnet per item at the rental
rate, and more than 100× less on electricity. At its error rates, that saving doesn't
buy a usable translation for this text.

## Setup

- **Test set:** `oic-insurance-acts@0.3` tuning set (`test_set.tuning.jsonl`, sha256
  `dd5caa26…`), 100 items, 50 per direction. The held-out set was **not** run.
- **Context:** glossary v2 (`data/public/v0.3/glossary.csv`, sha256 `7cbd9167…`) and the
  v0.3 translation memory (118 rows, hashing embedder, limit 3, min score 0.5), as in
  rounds 1–3.
- **Configuration:** the round 3 candidate.
  - Features `domain,glossary,register,context,memory,stable_prefix`.
  - `PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`, so both variants use
    `translate.v3@8e3ebf8f`. That is the manifest's `variant_prompt_templates`. Its
    top-level `prompt_template` names v1, which is what the other modes would use.
  - `--target-locale en-US`.
- **Models,** both at temperature 0:
  - `anthropic/claude-sonnet-5-5`.
  - `ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M`: Tencent's 4-bit GGUF, digest
    `c98ad63514f7`, on Ollama 0.40.21.
- **Hy-MT2 context window:** `num_ctx` 8192, set with
  `PARLANCE_LLM_COMPLETION_PARAMS`. **The manifest does not record it.**
  - The longest item, s66.3, needs 2,165 input and about 1,520 output tokens. That fits
    Ollama's default 4,096, but with little margin, and Ollama cuts an over-long prompt
    without an error.
  - With 8192 the model uses 5.8 GB and still runs 100% on the GPU. The exploratory run
    used the default 4096.
- **Hy-MT2 is almost deterministic at temperature 0.** 95 of its 100 outputs were
  identical in both runs, and in the power pass. The other 5 (s21, s68 and s85.2-i01
  en→th; s23 and s27 th→en) differ slightly, with the same chrF to one decimal. So its
  two runs mostly measure how the judge varies. Only 24 of Sonnet's 100 outputs were
  identical between runs (th→en chrF 70.6 and 70.2).
- **Runtime:**
  - Both models in one run per repeat, `--concurrency 1`, so that they share the same
    conditions and Ollama has no queue.
  - Timeout 300 s, 1 retry. No errors and no retries in 400 calls.
  - Run 1 took 8.9 min and run 2 took 8.8 min, on git `c46888f`.
- **Hardware and software:** Intel Core i5-14500, 32 GB RAM, NVIDIA RTX 3070 8 GB,
  Windows 11. LiteLLM 1.108.1, Python 3.12.12.
- **Scoring:** `eval-score`, as in round 3:
  - L1 gates.
  - L2 against glossary v2.
  - L3 COMET `Unbabel/wmt22-comet-da` with the reference.
  - L4 from the Opus 5.5 critic, run 3 times per item.
  - Weights 0.5 / 0.3 / 0.2.
- **Recorded:** both runs in Postgres (`experiments record`).
- **Spend:** about $12.80 in total.
  - Sonnet translation: $0.41 per run.
  - Critic: $5.53 and $5.56.
  - The estimate pass: $0.83.
  - Smoke checks: a few cents.

Reproduce:

```bash
M="ollama_chat/hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M"
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 PARLANCE_LLM_TIMEOUT_SECONDS=300 PARLANCE_LLM_NUM_RETRIES=1 \
PARLANCE_LLM_COMPLETION_PARAMS="{\"$M\": {\"num_ctx\": 8192}}" \
uv run --extra comet parlance eval --set data/public/v0.3/test_set.tuning.jsonl \
  --features domain,glossary,register,context,memory,stable_prefix --models "$M" \
  --glossary-csv data/public/v0.3/glossary.csv \
  --memory-file data/public/v0.3/translation_memory.csv \
  --target-locale en-US --concurrency 1
uv run --extra comet parlance eval-score runs/<id> --judge-repeats 3 --concurrency 6
V="llm[domain+glossary+register+context+memory+stable_prefix]"
uv run parlance eval-compare runs/<id> runs/<id> --variant-a "$V" --variant-b "$V@$M"
uv run parlance experiments record runs/<id>
```

## Files

- **Each run:** `run-1/` and `run-2/`, with `manifest.json`, `summary.md`,
  `comparisons.json`, `scorecard.json` and `scorecards.jsonl`. The scorecards hold scores
  only, no text.
- **The paired comparisons:** `compare-run-<n>-sonnet-vs-hy-mt2.json`.
- **Not committed:**
  - The outputs, in the git-ignored run folders `runs/20261206T055709Z` and
    `runs/20261206T060613Z`.
  - The power pass.
  - The single-pass critic annotations behind the artefact estimate.
