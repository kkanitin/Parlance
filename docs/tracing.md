# Tracing with Langfuse

Parlance can send one trace per translation to [Langfuse](https://langfuse.com):
the pipeline stages (segment, glossary lookup, translation memory, prompt,
model call, post-check) with timings, and on the model call the model, tokens
and cost. With the `refine` feature, the critic's and the refiner's calls are
`critique` and `refine` generations with their own model, tokens and cost.
Their metadata is counts only (segments sent, annotations by category and severity,
segments changed); the drafts, MQM annotations and refined text count as content (see
below). It is off unless you set both keys, and the core install never depends on it.

```bash
uv sync --extra langfuse   # not together with --extra comet: they need different protobuf versions
```

To send traces to Jaeger or another OpenTelemetry backend instead (never with text,
with the eval document and item, HTTP and SQL spans), see
[Observability](observability.md). Use one or the other: both configured is an error.

```bash
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_HOST=https://cloud.langfuse.com   # or your own server; this is the default
```

`translate`, `eval` and `eval-score` (the judge's scoring) then send their traces, and so
does the HTTP API.
Every trace of an eval run has the run id as its session (the same name as
`runs/<run id>/`), the tag `eval`, and the item id and variant. In Langfuse,
open the session to see one run. Setting only one key, or setting the keys
without the extra installed, stops with an error instead of running untraced.

**What is sent.** By default, metadata only: stage names and timings, mode,
language pair, domain, model, segment and term counts, warning count, tokens
and cost. No source text, prompts, outputs or glossary terms. A failed stage
reports its exception type, not its message, because provider errors can
repeat the request. Claims letters carry personal and health data (PDPA), so
keep this default for real documents.

To debug a bad output, you can also send the source text, the full prompt,
the raw model answer and error messages:

```bash
PARLANCE_TRACE_CONTENT=true
```

Use this only with test data, or with a Langfuse server you are allowed to
store that data on.

**Self-hosting.** To keep traces on your own servers, run Langfuse yourself
([self-hosting guide](https://langfuse.com/self-hosting); a single machine
runs it with Docker Compose). Then set `LANGFUSE_HOST` to its URL. With
a local model and a self-hosted Langfuse, neither text nor traces leave
your network.
