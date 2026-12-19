# Observability: OpenTelemetry traces in Jaeger

Parlance can send its traces to any OpenTelemetry backend over OTLP/HTTP. Jaeger runs
locally in one container. A trace shows where a translation or an eval run spent its time:

- every pipeline stage,
- each model call with its tokens and cost,
- the HTTP calls to the model provider,
- the Postgres queries,
- and, in the API, the request that started it all.

Traces never carry customer text.

Traces are for **debugging**. The official latency and cost numbers of an eval run are in
the run itself (`speed.json` and the experiment record; see
[Speed and cost](evaluation.md#speed-and-cost)). An eval never depends on a tracing
backend.

For per-translation traces with the option of sending content to a Langfuse server, see
[Tracing with Langfuse](tracing.md) instead. Parlance sends traces to one backend or the
other, not both: setting the Langfuse keys and an OTLP endpoint together is a
configuration error. That includes an endpoint your environment already exports (an
OpenTelemetry operator or collector sets `OTEL_EXPORTER_OTLP_ENDPOINT`): to use Langfuse
there, set `OTEL_SDK_DISABLED=true`.

## Start Jaeger

```bash
docker compose --profile tracing up -d jaeger
```

The UI is at <http://localhost:16686>, and spans are received on port 4318 (OTLP/HTTP).
Both ports are bound to loopback only. Jaeger keeps traces in memory, so they are gone when
the container stops (`docker compose --profile tracing stop jaeger`).

## Turn tracing on

Install the extra, then set the endpoint in `.env` or the environment:

```bash
uv sync --extra otel   # not together with --extra comet: they need different protobuf versions
```

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
OTEL_SERVICE_NAME=parlance-eval   # optional; default parlance
```

Every `translate`, `eval` and `eval-score` command, and the API, then sends traces. Tracing
follows the standard variables:

| Variable | Effect |
| --- | --- |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Base URL; `/v1/traces` is appended. Unset = no tracing. |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | The traces URL itself, used as is; wins over the base URL. |
| `OTEL_SERVICE_NAME` | The service the traces appear under in Jaeger. |
| `OTEL_SDK_DISABLED=true` | Off, even with an endpoint set. |
| `OTEL_EXPORTER_OTLP_TIMEOUT` | How long one export may take, in seconds. Parlance's default is 2 (see below). |

With an endpoint set but no `otel` extra, a command stops with an error naming the
install command instead of running untraced. `eval-score` is the exception: it warns and
scores untraced, because scoring with COMET needs the `comet` extra, which cannot be
installed with `otel` or `langfuse`.

**The app in Docker.** The app container never uses the `OTEL_EXPORTER_OTLP_*` endpoints
in `.env`: those point at `localhost`, which is the host's, and the default image is the
core install, which would refuse to start with an endpoint set. To build the image with
the extra and send its traces to the Jaeger service in the same stack, set this in `.env`
and rebuild (`docker compose --profile tracing up -d --build`):

```bash
PARLANCE_OTEL=true
```

The container then sends to `http://jaeger:4318`. To send them elsewhere, also set
`PARLANCE_DOCKER_OTLP_ENDPOINT` (a base URL, as `OTEL_EXPORTER_OTLP_ENDPOINT`).

**Backend down.** With an endpoint set and nothing listening, translations and evals
run as usual. The spans are dropped, the exporter logs a warning, and a command waits at
most about 2 seconds at exit before giving up.

## Read a trace

An eval run (`uv run parlance eval ...`) makes one trace per variant, document and
direction:

```
document                       parlance.variant, doc_id, direction, run_id, items
└─ item                        parlance.item_id, elapsed_ms, rate_limit_retries, failed
   └─ translate                features, mode, direction, prompt_version, tokens, cost_usd
      ├─ segment               ┐
      ├─ glossary_lookup       │ parlance.stage = retrieve
      ├─ translation_memory_…  │
      ├─ build_prompt          ┘
      ├─ model_call            parlance.stage = translate; gen_ai.* tokens, parlance.cost_usd
      │  └─ POST               the provider call: URL without its query, status
      ├─ post_check            parlance.stage = check
      ├─ critique / refine     with the refine feature: stage critique / refine
      └─ quality_estimate      with --quality-estimate: stage quality
```

Document-context variants (`summary`, `defined_terms`) run their document step inside the
first item of each document. `eval-score` traces each item as a `score` span, and the
judge's `critique` under it has `parlance.stage = judge`. In the API, the request
(`POST /translate`) is the root, with `translate` and its Postgres queries under it.

To find a run in Jaeger:

1. Pick the service (`parlance` or your `OTEL_SERVICE_NAME`) and the operation
   `document`.
2. Search by tag `parlance.run_id=<run id>`. The run id is the `runs/<run id>/` directory
   name.

To find one item, search `parlance.item_id=<id>`.

The attributes, all metadata:

- **Every span of an eval item:** `parlance.run_id`, `parlance.item_id`, `parlance.variant`,
  and `session.id` (the run id).
- **`translate`:**
  - `parlance.direction` (`en->th`), `parlance.lang_pair` (with locales);
  - `parlance.mode`, and `parlance.features` (the feature set);
  - `parlance.prompt_version` (the prompt template id);
  - `parlance.input_tokens`, `parlance.output_tokens`, `parlance.cost_usd` (the whole
    translation);
  - segment, term and warning counts.
- **Each model call:**
  - `gen_ai.operation.name`, `gen_ai.request.model`, and `gen_ai.provider.name` (the
    LiteLLM prefix, such as `openai`);
  - `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`, plus the cached-token
    counts;
  - `parlance.cost_usd` and `parlance.pricing`.

  Cost is our own price table's (PAR-201). It is missing for an unpriced model, such as a
  local one.
- **A failed span:** status ERROR, with `error.type` set to the exception's type.

## What is never sent

No source text, translation, prompt, model output, glossary term or error message ever
goes into a span. This holds whatever `PARLANCE_TRACE_CONTENT` says, because that setting
is Langfuse's.

Every span passes through a scrubbing step before it is exported, whichever library made
it. The HTTP, Postgres and FastAPI instrumentations record an error's message and stack
trace by default, and a Postgres error quotes the failing row. The scrubbing step drops
those, and the caller details listed below. Specifically:

- **Failed stages and failed calls:** a failed span records only its exception type, in
  its status and `error.type`. Parlance's own spans never record the exception. For other
  spans, the exception event (message and stack trace) is dropped and the status
  description is cut to the type.
- **HTTP calls:** spans for calls to the model and machine translation providers keep the
  method, status and URL without its query (some providers take their API key as `?key=`)
  or any user name and password. No header or body is recorded.
- **Postgres:** spans record the SQL statement with its placeholders. Parameter values,
  which hold glossary entries and translation memory, are not captured, and neither is
  an error's message.
- **API requests:** server spans record method, route and status. No body or header is
  recorded (the User-Agent and Host headers are dropped), nor the caller's IP address and
  port. URLs lose their query. Static files are left out.
- **LiteLLM:** it writes no spans of its own. Its message logging is still switched off
  whenever tracing is on.

`tests/unit/test_tracing_otel.py` checks this. It runs eval items with summary, window,
defined terms and refine, plus a failing model call whose error echoes the source. It then
asserts that no source, translation, prompt or error text appears anywhere in the exported
spans. It also checks a failing SQL statement and an API request that fails with the
source in its error.

## Overhead

| Measured | Result |
| --- | --- |
| Offline pipeline (fake model, `full` mode, 7 spans per translation), batched OTLP export to a local Jaeger, no span dropped | **about 0.5 ms per translation** (1.4 ms with tracing off, 1.9 ms with it on; median of 5 × 1,000 translations, twice) |
| Real model call | 1.6 to 2.6 s on a local 7B model, longer on cloud models |

So tracing adds well under 0.1% to an eval item. Measured on 2026-12-19 on the
development machine (Windows 11, Python 3.12).

Two caveats:

- **Very high span rates.** Above several thousand spans a second, the batch processor's
  queue (2,048 spans) fills and drops spans, and logs `Queue full, dropping Span`. A real
  eval, paced by model calls, stays far below that.
- **Start-up cost.** Importing the SDK adds a little to a command's start.
