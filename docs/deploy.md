# Deploying Parlance

How to run the whole stack (Postgres, migrations, the API and the UI) in a customer's
environment with one `docker compose up`, load their glossary and translation memory,
upgrade it, and what it costs to run.

## Contents

- [What runs](#what-runs)
- [Prerequisites](#prerequisites)
- [Start it](#start-it)
- [Configuration](#configuration)
- [Ports and access](#ports-and-access)
- [Load the customer's glossary and translation memory](#load-the-customers-glossary-and-translation-memory)
- [Data-residency option: local model](#data-residency-option-local-model)
- [Upgrade](#upgrade)
- [Cost and latency per 1,000 segments](#cost-and-latency-per-1000-segments)
- [Limits of this image](#limits-of-this-image)

## What runs

| Service | What it does |
| --- | --- |
| `postgres` | Postgres 16 with pgvector: glossary and translation memory ([ADR 0002](adr/0002-postgres-for-glossary-and-translation-memory.md)). Data in the `pgdata` volume. |
| `migrate` | One-shot: `alembic upgrade head`, then exits. Runs on every `up`. |
| `app` | The API and the UI (`/ui`) on port 8000. Starts only after `migrate` exits successfully; healthcheck on `GET /health`. Eval output in the `runs` volume. |

`app` and `migrate` run the same image, built from the [`Dockerfile`](../Dockerfile):
Python 3.12 slim (pinned by digest), the torch-free core install only, running as a
non-root user (UID 10001).

## Prerequisites

- Docker Engine with Compose v2.24 or later (`docker compose version`).
- A copy of this repository on the host, to build the image.
- One of:
  - a key for a cloud LLM provider that LiteLLM supports (Anthropic, OpenAI, Azure,
    Bedrock, …), and outbound HTTPS to it; or
  - a GPU host for the [local model](#data-residency-option-local-model). Nothing then
    leaves the network.
- About 2 GB of disk for the app image (more for a local model: qwen3:8b is about 5 GB).

## Start it

```bash
cp .env.example .env              # set the provider key and model; see Configuration
docker compose up -d --build
docker compose ps                 # migrate: exited (0); postgres and app: healthy
curl http://localhost:8000/health
```

Then open <http://localhost:8000/ui>. The database starts empty: load a glossary and
translation memory next.

## Configuration

Everything is read from environment variables. `app` reads `.env` (copied from
[`.env.example`](../.env.example), which documents every setting); nothing in the image
or the compose file is specific to one machine. The ones a deploy needs:

| Variable | Default | Meaning |
| --- | --- | --- |
| `PARLANCE_LLM_MODEL` | `anthropic/claude-sonnet-5-5` | Any LiteLLM model string. |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, … | unset | The provider key; LiteLLM reads it directly. |
| `PARLANCE_DOCUMENT_TRANSLATION_ENABLED`, `PARLANCE_MEDIA_TRANSLATION_ENABLED` | `false` | Turn on document translation, and audio and video translation. While one is off, its UI pages (and `POST /translate/document`) answer 404. |
| `PARLANCE_EMBEDDER` | `hashing` | Translation memory embedder. Must match the one used at import. |
| `PARLANCE_QUALITY_ESTIMATE`, `PARLANCE_JUDGE_MODEL`, `PARLANCE_REVIEW_THRESHOLD` | off, model, 0.7 | Needs-review flags ([usage](usage.md#confidence-and-needs-review-flags)). |
| `PARLANCE_CRITIC_MODEL` | `anthropic/claude-opus-5-5` | MQM critic for the optional refine pass; a different model from the translator's. |
| `PARLANCE_NATURALIZE_MEANING_MODEL` | `anthropic/claude-opus-5-5` | Checks each naturalize rewrite against its source; blank = the translator's model. |
| `PARLANCE_REFINE_SCOPE`, `PARLANCE_REFINE_MIN_SEVERITY` | `all`, `minor` | Which segments the refine pass reviews (`all` or `needs_review`) and the lowest severity it fixes. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | `parlance` | Database credentials. **Set your own password before the first `up`** (see below). |
| `PARLANCE_BIND`, `PARLANCE_PORT` | `127.0.0.1`, `8000` | Where the host publishes the app. |
| `POSTGRES_BIND`, `POSTGRES_PORT` | `127.0.0.1`, `5432` | Where the host publishes Postgres. |
| `PARLANCE_IMAGE` | `parlance:latest` | Image name, e.g. your registry's tag. |

Inside the stack, the containers get the database as parts (`PARLANCE_DATABASE_HOST=postgres`
and `PARLANCE_DATABASE_USER`, `_PASSWORD`, `_NAME` from the `POSTGRES_*` variables) and
build the URL from them, escaping the password. A set `PARLANCE_DATABASE_HOST` replaces
`PARLANCE_DATABASE_URL`, so the `localhost` URL in `.env`, meant for the CLI on the host,
is ignored by the containers. To use the customer's own Postgres instead of the bundled
one, point those `PARLANCE_DATABASE_*` parts at it in an override file.

Settings that only make sense on one machine, such as a bind mount to a host folder instead
of the `pgdata` volume, belong in a personal compose file of your own. The name
`docker-compose-local.yml` is git-ignored for this purpose, so such a file is never
committed. The supported entry points are `docker-compose.yml` and, for a local model,
`docker-compose.local-llm.yml`.

Postgres reads `POSTGRES_PASSWORD` only when the `pgdata` volume is first created.

Changing it later leaves the database on the old password and `migrate` fails to log in.
To change it, run
`docker compose exec postgres psql -U parlance -c "ALTER USER parlance PASSWORD '<new>'"`,
then update `.env` and `docker compose up -d`.

The image sets `LITELLM_LOCAL_MODEL_COST_MAP=True`, so LiteLLM uses its bundled price
table instead of downloading one from GitHub at start-up.

## Ports and access

| Port | Service | Published on |
| --- | --- | --- |
| 8000 | API and UI | `127.0.0.1` by default |
| 5432 | Postgres | `127.0.0.1` by default |

**The API and UI have no authentication.** Keep the default loopback binding and put the
app behind the customer's reverse proxy, VPN or SSO gateway. Set `PARLANCE_BIND=0.0.0.0`
only when such a layer controls who can reach the port. Postgres does not need to be
published at all once the data is loaded through the container (next section).

**Access logs hold document links.** The UI's document page (ADR 0011) keeps each
translated document for an hour under a random id that appears in request paths
(`/ui/translate/document/jobs/<id>`, `?job=<id>`). uvicorn's access log, on in this
image, records those paths, and for that hour an id opens the document. Treat the app's
and the proxy's access logs as sensitive, or add `--no-access-log` to the `uvicorn`
command.

**Request size.** The upload routes (`POST /translate/document`, and the UI's document
page, terminology QA pairs file and review sheet) refuse a request whose `Content-Length` is over
`PARLANCE_DOCUMENT_MAX_MB` plus 1 MB for the form around the file, with 413, before
reading the body, and refuse an upload with no `Content-Length` (411). Set the same limit
on the reverse proxy so oversized bodies stop there, e.g. for nginx with the default
20 MB:

```nginx
client_max_body_size 21m;   # PARLANCE_DOCUMENT_MAX_MB + 1
```

If you change `PARLANCE_DOCUMENT_MAX_MB`, change the proxy limit with it.

The UI's audio and video page (`/ui/translate/media`) has its own, larger limit,
`PARLANCE_MEDIA_MAX_MB` (default 1024 MB), so give that path its own proxy limit:

```nginx
location = /ui/translate/media { client_max_body_size 1025m; proxy_pass http://app; }
```

A recording is spooled to disk by the server while it uploads and then copied into a
private temporary folder, which is deleted once it is transcribed. Leave room in the
container's temporary directory for two copies of each recording in progress (up to 4).

## Load the customer's glossary and translation memory

Run the CLI in a one-off `app` container with the customer's files mounted read-only.
The formats are in [Data rules and file formats](data-formats.md); the
[playbook](playbook-new-domain.md) covers building and checking them first.

```bash
docker compose run --rm -v "$PWD/customer:/import:ro" app \
  parlance glossary import /import/glossary.csv
docker compose run --rm -v "$PWD/customer:/import:ro" app \
  parlance memory import /import/translation_memory.csv
```

Both imports store both directions and are idempotent: rerunning the glossary import
updates changed terms, and rerunning the memory import adds only new segments. Imports are tagged with the embedder in use; if you change
`PARLANCE_EMBEDDER`, import the memory again. Reviewed translations sent through the UI
or `POST /review` are written to the same memory while the app runs.

To try the stack before the customer's files arrive, the image includes the sample
insurance glossary and memory:

```bash
docker compose run --rm app parlance glossary import data/glossary.csv
docker compose run --rm app parlance memory import data/translation_memory.csv
```

## Data-residency option: local model

**Customer text never leaves the network.** The override file
[`docker-compose.local-llm.yml`](../docker-compose.local-llm.yml) adds an Ollama
server to the stack and points the app at it:

```bash
docker compose -f docker-compose.yml -f docker-compose.local-llm.yml up -d --build
```

What it does:

- Starts `ollama` (pinned image, not published to the host) and a one-shot
  `ollama-pull` that downloads `PARLANCE_LOCAL_MODEL` (default `qwen3:8b`) into the
  `ollama` volume. The app waits for the download.
- Sets the app's model to `ollama_chat/<model>` at `http://ollama:11434`, turns the
  model's thinking off, and sets a 300 s timeout with no retries.
- Blanks every setting that could send text elsewhere: provider keys, extra models and
  endpoints, the separate judge and naturalize meaning-check models (both then use the
  local model), Langfuse and the Google and DeepL baselines.

The GPU block needs the NVIDIA Container Toolkit on the host. Without a GPU, delete
the `deploy:` block from the override; it runs on CPU, many times slower.

**Measure before promising quality.** On the insurance test set, qwen3:8b with glossary
and memory scored 61.4 chrF into Thai against 78.4 for the cloud model, with near-equal
terminology (98% vs 100%). See [Local model vs cloud model](results.md#local-model-vs-cloud-model)
and [Integrating a local LLM](local-llm.md) for other servers (vLLM, LM Studio), other
models and how to compare them on the customer's eval set.

## Upgrade

```bash
git pull                                # or check out the release tag
docker compose up -d --build
```

The new image is built, `migrate` runs `alembic upgrade head` against the existing
database, and only then is `app` recreated. Data stays in the `pgdata` volume. Back up
first in production:

```bash
docker compose exec postgres pg_dump -U parlance parlance > parlance-backup.sql
```

If `migrate` fails, the new `app` does not start; `docker compose logs migrate` shows
why. Fix the cause, or check out the previous tag and rebuild, before running `up` again.

## Cost and latency per 1,000 segments

From the measured runs in [Results](results.md), on the public insurance test set
(statute text, 622 items). **The test set was reviewed by an LLM, not a native
speaker**, so take the quality figures as indicative. Cost is the model provider's fee
only, not the host. A segment here is one eval item: one statute sentence or short
section, sent with its glossary and memory context.

| Model | Mode | Cost / 1k segments en→th | Cost / 1k segments th→en | Latency per item, one at a time |
| --- | --- | --- | --- | --- |
| Sonnet 5.5 (cloud) | `full` (glossary + memory) | USD 4.02 | USD 2.51 | about 2.2 s en→th, 1.7 s th→en |
| Sonnet 5.5 (cloud) | `glossary` | USD 2.74 | USD 1.78 | about 2.2 s en→th, 1.7 s th→en |
| Haiku 5.5 (cloud) | `full` | USD 0.26 | USD 0.13 | not reported |
| qwen3:8b on an RTX 3070 (local) | `full` | no API fee (not priced) | no API fee (not priced) | 2.5 s en→th, 1.3 s th→en |

Sources: [baseline](results.md#baseline-sonnet-55-on-the-insurance-test-set),
[Haiku vs Sonnet](results.md#cheaper-model-haiku-55-vs-sonnet-55) and
[local vs cloud](results.md#local-model-vs-cloud-model).

So 1,000 such items one at a time take about 30–40 minutes with Sonnet. Requests in
parallel cut that: the same eval run at `--concurrency 8` took 7.8 minutes instead of
64 (8.2x) for the same cost. The optional quality estimate adds one judge call per
item; with Haiku 5.5 as the judge it cost about USD 0.17 for 622 items
([needs-review flagging](results.md#needs-review-flagging-can-a-reviewer-skip-most-segments)).
For a local model, set a price per token from the GPU's hourly cost to compare
([Cost](local-llm.md#cost)).

## Limits of this image

- **Core install only.** No `bge-m3` embedder, Docling PDF parsing, COMET scoring or
  audio/video transcription: those extras pull torch or large models. Build your own
  image with `uv sync --frozen --no-dev --extra <name>` if a customer needs one. The
  audio and video page then says "Audio and video are not set up here"; transcribing
  needs the `audio` extra, and a video also needs `ffmpeg` in the image.
- **One worker.** uvicorn runs one process; the LLM call dominates latency, and
  FastAPI runs translations in a thread pool. Scale out by running more `app`
  replicas behind the proxy; the UI's document and audio/video pages keep their jobs in
  one process's memory (ADR 0011), so they need sticky sessions across replicas. The JSON API does not.
- **No authentication or TLS** in the app; see [Ports and access](#ports-and-access).
