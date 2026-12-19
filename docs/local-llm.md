# Integrating a local LLM

How to run Parlance on a model hosted on your own machine or server instead of
a cloud API, and how to measure what that costs in quality.

> **Two models measured so far, both on an RTX 3070.**
>
> - **`qwen3:8b` on Ollama, thinking off:** compared with the cloud model on the
>   public v0.2 test set. See
>   [Local model vs cloud model](results.md#local-model-vs-cloud-model).
> - **Tencent's Hy-MT2-7B** (`hf.co/tencent/Hy-MT2-7B-GGUF:Q4_K_M`): scored on the v0.3
>   tuning set, untuned in
>   [Exploratory: Hy-MT2-7B](results.md#exploratory-hy-mt2-7b-as-a-local-translator-on-the-tuning-set)
>   and on the tuned configuration in
>   [Model selection](results.md#model-selection-sonnet-55-vs-hy-mt2-7b-on-the-tuned-configuration).
>   It is far cheaper than Sonnet 5.5 but significantly worse on MQM errors, so it was
>   not chosen. The v0.3 references were reviewed by an LLM, not a native speaker, and
>   the set is statute text only. The MQM judge is Advisory (PAR-205).
>
> Other models in this guide are untested. Treat them as candidates to measure, not
> recommendations.

## Contents

- [Why run locally](#why-run-locally)
- [How it works](#how-it-works)
- [1. Start a local model server](#1-start-a-local-model-server)
- [2. Point Parlance at it](#2-point-parlance-at-it)
- [3. Check that it works](#3-check-that-it-works)
- [4. Compare it with the cloud model](#4-compare-it-with-the-cloud-model)
- [Cost](#cost)
- [Numbering failures](#numbering-failures)
- [Parallel requests](#parallel-requests)
- [Using a local model through the HTTP API](#using-a-local-model-through-the-http-api)
- [What a run records](#what-a-run-records)
- [Settings reference](#settings-reference)
- [Troubleshooting](#troubleshooting)

## Why run locally

Claims letters and customer emails contain personal and health data. Under
Thailand's PDPA and insurers' IT policies, "the data never leaves our servers"
is often a procurement requirement. A local model also has no per-call fee.

The trade-off is quality. Parlance can measure how much quality a local model
loses against the cloud model, and how much the glossary and translation
memory recover, in one eval run with confidence intervals.

## How it works

Parlance calls every LLM through [LiteLLM](https://docs.litellm.ai/). The
model is a LiteLLM model string, and its prefix selects the provider:

| Server | Model string | Default endpoint |
|---|---|---|
| Ollama | `ollama_chat/<model>` (uses Ollama's `/api/chat`) | `http://localhost:11434` |
| vLLM | `hosted_vllm/<served model name>` | none; set it (usually `http://localhost:8000/v1`) |
| LM Studio, llama.cpp server, any OpenAI-compatible server | `hosted_vllm/<model>` or `openai/<model>` | none; set it (LM Studio: `http://localhost:1234/v1`) |

So switching to a local model only means changing two settings. Nothing else
in the pipeline changes. The prompt, glossary, translation memory and term
check are the same for every model.

## 1. Start a local model server

**Ollama** (simplest; Windows, macOS, Linux). Install it from
[ollama.com](https://ollama.com), then:

```bash
ollama pull qwen3:8b          # any model you want to test
ollama list                   # confirms the exact tag
curl http://localhost:11434/api/tags   # the server is up
```

**vLLM** (Linux + NVIDIA GPU; faster for many requests):

```bash
vllm serve Qwen/Qwen3-8B --port 8000
curl http://localhost:8000/v1/models
```

**LM Studio**: load a model and start the local server from the Developer tab
(default port 1234).

**Hardware.** As a rough guide, a 7–8B model quantized to 4 bits needs about
5–6 GB of GPU memory, so it fits an 8 GB card. Larger models need more memory
or run partly on the CPU, which is much slower.

**Which model?** Pick models that claim Thai support, for example the Qwen3
family, Gemma 3, or Thai-tuned models such as Typhoon. None of them has been
measured with Parlance yet; step 4 shows how to do that.

## 2. Point Parlance at it

Put the settings in `.env` (see `.env.example`), or export them in your shell.

**Ollama:**

```bash
PARLANCE_LLM_MODEL=ollama_chat/qwen3:8b
PARLANCE_LLM_API_BASE=http://localhost:11434
```

**vLLM, LM Studio or another OpenAI-compatible server:**

```bash
PARLANCE_LLM_MODEL=hosted_vllm/Qwen/Qwen3-8B    # the name the server serves
PARLANCE_LLM_API_BASE=http://localhost:8000/v1  # LM Studio: http://localhost:1234/v1
```

**Timeouts and retries.** The defaults suit a cloud API. A local model on one
GPU is slower, its first call also loads the weights, and a retry repeats the
whole generation. Use:

| Setting | Cloud default | Local suggestion |
|---|---|---|
| `PARLANCE_LLM_TIMEOUT_SECONDS` | 60 | 300 |
| `PARLANCE_LLM_NUM_RETRIES` | 2 | 0 |

In PowerShell, set a variable for the session with
`$env:PARLANCE_LLM_MODEL = "ollama_chat/qwen3:8b"`, or use `.env`.

**Reasoning models.** Qwen3 and other "thinking" models reason before they
answer. Ollama keeps the reasoning out of the translation, but it still costs
the tokens and the time: in the PAR-32 smoke test, about 90% of qwen3:8b's
output tokens were reasoning. Turn it off per model:

```bash
PARLANCE_LLM_COMPLETION_PARAMS='{"ollama_chat/qwen3:8b": {"think": false}}'
```

On an RTX 3070 this cut one `full` call from 639 to 99 output tokens and from
16 s to 6 s. The setting passes extra arguments to `litellm.completion` for the
named model only, so a cloud model in the same run never receives them. It
cannot override what Parlance sets itself (model, messages, temperature,
timeout, retries, endpoint). Each run's manifest records the parameters per
model.

## 3. Check that it works

```bash
# The prompt, without calling the model:
uv run parlance translate --mode glossary --glossary-csv data/glossary.csv --dry-run \
  "The insured must pay the premium before the grace period ends."

# A real translation. The grey footer names the model, latency, tokens and cost:
uv run parlance translate --mode glossary --glossary-csv data/glossary.csv \
  "The insured must pay the premium before the grace period ends."

# Try a model once without changing your settings:
uv run parlance translate --model ollama_chat/qwen3:8b --mode plain "Your claim has been received."
```

**Smoke test.** This checks that `plain`, `glossary` and `full` each return
Thai text through the real server. It does not judge quality. It is skipped
unless `PARLANCE_SMOKE_LOCAL_MODEL` is set, and it never runs in CI.

```bash
PARLANCE_SMOKE_LOCAL_MODEL=ollama_chat/qwen3:8b \
PARLANCE_SMOKE_LOCAL_API_BASE=http://localhost:11434 \
uv run pytest -m local_llm -s
```

Then run a short eval on the public test set:

```bash
uv run parlance eval --set data/public/v0.2/test_set.jsonl --limit 20 \
  --modes plain,glossary,full \
  --glossary-csv data/public/v0.2/glossary.csv \
  --memory-file data/public/v0.2/translation_memory.csv
```

While it runs, each finished item prints a progress line to stderr, such as
`[412/1866  22%] full@ollama_chat/qwen3:8b  life-act-s18  3/3 terms  errors 0  ETA 11:46`.
The finish time assumes the rest of the run goes at the pace so far, so it
moves when the run switches from a fast model to a slow one. `--quiet` turns
the lines off. When you log a long run, redirect stderr to a file
(`2> eval.log`) rather than piping it through `tail`, which shows nothing
until the run ends.

In `summary.md`, look at **Errors**, **Numbering failures** and
**Avg latency** first. If those look fine, look at chrF and term accuracy.

## 4. Compare it with the cloud model

Keep `PARLANCE_LLM_MODEL` set to the cloud model and name the local model per
variant. Append `@<model>` to a mode, or use `--models` to do that for every
LLM mode in the run:

```bash
# PARLANCE_LLM_MODEL=anthropic/claude-sonnet-5-5 (the default)
uv run parlance eval --set data/public/v0.2/test_set.jsonl \
  --modes plain,glossary,full --models ollama_chat/qwen3:8b \
  --glossary-csv data/public/v0.2/glossary.csv \
  --memory-file data/public/v0.2/translation_memory.csv
# same as --modes plain,glossary,full,plain@ollama_chat/qwen3:8b,glossary@…,full@…
```

This runs six variants in one run, on the same items. The summary then has:

- **Model comparison:** each `<mode>@<model>` minus the same mode on the
  default model, with a 95% interval and a Holm-corrected p-value, paired by
  item. A negative Δ chrF is what switching to the local model costs in that
  mode.
- **Difference vs `glossary`:** `full@<model>` is compared with
  `glossary@<model>`, never with another model's `glossary`. Read the Model
  comparison rows from `plain` to `full` to see whether glossary and memory
  narrow the gap.
- The main table, with **Numbering failures** and **Cost / 1k items** per
  variant.

**Endpoints in a mixed run.** `PARLANCE_LLM_API_BASE` belongs to
`PARLANCE_LLM_MODEL` only, so the cloud model is never sent to your server.
Ollama models default to `http://localhost:11434`. Any other local model needs
its own endpoint:

```bash
PARLANCE_LLM_API_BASES='{"hosted_vllm/Qwen/Qwen3-8B": "http://localhost:8000/v1"}'
```

**Retries in a mixed run.** Timeout and retries apply to every model in the
run. `parlance eval` also waits out rate limits (HTTP 429) with backoff
whatever `PARLANCE_LLM_NUM_RETRIES` is, but other transient errors (timeouts,
overloaded servers) are only retried by it. For a long mixed run, keep 1–2
retries and a timeout long enough for the local model.

**Run time and cost.** The v0.2 baseline (622 items, three LLM modes on the
cloud model) took about an hour and cost about USD 4.70 in LLM calls. A mixed
run adds the local model's time on top, at no API cost.

## Cost

LiteLLM has no price for a model on your own server. For some Ollama models it
lists 0.0, which is a placeholder, so Parlance treats that as no price too.
The summary then shows **not priced** instead of a misleading 0.

To compare cost with the cloud, set your own rates in USD per 1,000 tokens.
One way to get them is the GPU's hourly cost divided by the tokens it produces
per hour:

```bash
PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS=0.0002
PARLANCE_LLM_USD_PER_1K_OUTPUT_TOKENS=0.0008
```

These rates apply only to models LiteLLM has no price for: local models, and
also a cloud model newer than the pinned LiteLLM price table. Costs from them
are marked **(configured)** in the summary. **Cost / 1k items** puts local and
cloud models on the same scale.

**A measured example (PAR-209).** Hy-MT2-7B on an RTX 3070, one request at a time,
averaged 195 W of GPU board power (`nvidia-smi power.draw`) and 2.8 s per item. That is
about 0.15 Wh per item. At about $0.12 per kWh, the electricity comes to about $0.03 per
1,000 en→th items and $0.01 per 1,000 th→en items. At a rental rate of $0.13 per
GPU-hour, it is about $0.15 and $0.05. Sonnet 5.5 costs $4.8 and $3.4 for the same items.
The method and its assumptions are in the
[model selection write-up](results/2026-12-06-model-selection-oic-v0.3/README.md#cost-and-speed).

## Numbering failures

All segments of an item go to the model in one call as `[n]` lines, and the
answer must keep the numbers. Small models sometimes drop them. Parlance then
keeps the text but cannot align it to segments, and adds the warning
`segment numbering not preserved`.

The summary's **Numbering failures** column counts those outputs per variant
(count and share of successful LLM translations), so a weak model cannot
quietly lose segments. There is no one-segment-per-call fallback yet. It will
be added only if real runs show frequent failures.

**Extra text.** A small model may also explain its translation, repeat a
sentence or invent content. These outputs can still score well on chrF and
term accuracy. Parlance warns when an output is much longer than the source
needs, or has markdown (headings, bold, bullets) that the source doesn't, and
the summary's **Extra text** column counts those outputs per variant. In the
v0.2 run it flagged 5 of 1,866 qwen3:8b outputs, all wrong, and none from the
cloud model. With thinking on, qwen3:8b appended a markdown explanation; that
is caught too. Review flagged outputs by hand; the warning never changes the
text.

## Parallel requests

`parlance eval --concurrency N` sends up to N calls at once. A local server
only runs as many at once as it has slots; the rest wait in its queue, and
the wait counts toward `PARLANCE_LLM_TIMEOUT_SECONDS`.

- **Ollama:** `OLLAMA_NUM_PARALLEL` slots per model, default 1, so
  `--concurrency` above 1 gains nothing until you raise it. Each slot adds a
  full context's memory (`OLLAMA_NUM_PARALLEL` x `OLLAMA_CONTEXT_LENGTH`), so
  raise it a step at a time and check with `ollama ps` that the model still
  runs fully on the GPU. Set `--concurrency` to the same number.
- **vLLM and other batching servers** run many requests together; try 4–8
  and keep the value where the run stops getting faster.
- Ollama answers 503 when its queue (`OLLAMA_MAX_QUEUE`, default 512) is
  full. That is not a rate limit, so eval does not back off on it.

In a mixed run the same `--concurrency` applies to the cloud and the local
model; pick the value the local server can take.

## Using a local model through the HTTP API

The API uses `PARLANCE_LLM_MODEL` by default. A request may name another model
in `"model"`, but only one the server is configured for:
`PARLANCE_LLM_MODEL`, a model listed in `PARLANCE_LLM_MODELS`, or a key of
`PARLANCE_LLM_API_BASES`. Any other model gets HTTP 422, so a caller cannot
make the server call an arbitrary model with its keys.

```bash
PARLANCE_LLM_MODELS='["ollama_chat/qwen3:8b"]' uv run uvicorn parlance.api.app:app

curl -X POST localhost:8000/translate -H 'content-type: application/json' \
  -d '{"text": "Your claim has been received.", "source_lang": "en", "target_lang": "th",
       "mode": "glossary", "model": "ollama_chat/qwen3:8b"}'
```

The response's `"mode"` is then `glossary@ollama_chat/qwen3:8b`.

## What a run records

So that a local run can be audited and repeated, `manifest.json` records:

| Field | Content |
|---|---|
| `llm_endpoint` | The default model's endpoint as scheme, host and port only (no credentials or path). `null` for a cloud model on its provider's default. |
| `llm_model_details` | For Ollama: digest, quantization and parameter size, as the server reports them. Best effort; `null` if the server can't be reached. |
| `variant_models` | Which model each variant ran on. |
| `llm_models` | Each model in the run, with its endpoint, (Ollama) details and `completion_params`. |
| `pricing` | The configured rates, if any. Each row under `summary` also has its `pricing` source: `provider`, `configured` or `not priced`. |

The summary header names the default model and its endpoint, and lists any
other models with an `Also:` line.

## Settings reference

| Setting | Default | Meaning |
|---|---|---|
| `PARLANCE_LLM_MODEL` | `anthropic/claude-sonnet-5-5` | Default LiteLLM model string |
| `PARLANCE_LLM_API_BASE` | unset | Endpoint of the default model only |
| `PARLANCE_LLM_API_BASES` | `{}` | JSON map of model to endpoint, for other models |
| `PARLANCE_LLM_MODELS` | `[]` | JSON list of extra models the HTTP API accepts |
| `PARLANCE_LLM_COMPLETION_PARAMS` | `{}` | JSON map of model to extra `litellm.completion` arguments, e.g. `{"think": false}` |
| `PARLANCE_LLM_TIMEOUT_SECONDS` | 60 | Per call; shared by all models |
| `PARLANCE_LLM_NUM_RETRIES` | 2 | Per call; shared by all models |
| `PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS` | unset | Rate for models without a LiteLLM price |
| `PARLANCE_LLM_USD_PER_1K_OUTPUT_TOKENS` | unset | Rate for models without a LiteLLM price |

CLI options: `translate --model <m>` (one call); `eval --models <m1,m2>`
(every LLM mode on each model); `eval --modes <mode>@<model>` (one variant).

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Connection refused or "error: …" on the first call | The server isn't running or listens on another port. Check `curl <endpoint>/api/tags` (Ollama) or `<endpoint>/models` (OpenAI-compatible). |
| Timeout on the first call only | The model is loading into memory. Raise `PARLANCE_LLM_TIMEOUT_SECONDS` or warm it up with one `translate` call. |
| Model not found | The tag differs from what the server has. Use the exact name from `ollama list` or `/v1/models`. |
| API returns 422 "model … is not configured" | Add the model to `PARLANCE_LLM_MODELS` or `PARLANCE_LLM_API_BASES` and restart the API. |
| A cloud model's calls go to the local server | Don't put a local URL in `PARLANCE_LLM_API_BASE` while the default model is a cloud model. Use `PARLANCE_LLM_API_BASES` for the local model. |
| Slow calls with many output tokens for a short sentence | A reasoning model is thinking first. Set `PARLANCE_LLM_COMPLETION_PARAMS` (see [Reasoning models](#2-point-parlance-at-it)). |
| Thai prints as garbled characters on Windows | The console isn't UTF-8. Set `PYTHONUTF8=1`. |
| High **Extra text** | The model adds explanations or repeats itself. For a reasoning model, turn thinking off; otherwise try a larger model. |
| High **Numbering failures** | The model can't follow the `[n]` format reliably. Try a larger or instruction-tuned model. |
| Cost shows **not priced** | Expected for local models. Set the `PARLANCE_LLM_USD_PER_1K_*` rates. |
| Many errored items in a mixed run | Transient errors with retries at 0 (rate limits are retried by eval anyway). Use 1–2 retries; check `results.jsonl` for the error. |
| Timeouts only with `--concurrency` | Calls are waiting in the server's queue. Set `--concurrency` to the server's parallel slots (`OLLAMA_NUM_PARALLEL`) or raise the timeout. |
