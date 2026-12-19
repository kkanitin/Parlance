# Parlance app image: API + UI (`/ui`), Alembic migrations and the `parlance` CLI.
# Torch-free core install only (no extras), so bge-m3, Docling, COMET and audio are not in it.
# Base images are pinned by digest; update tag and digest together.

FROM ghcr.io/astral-sh/uv:0.9.26@sha256:9a23023be68b2ed09750ae636228e903a54a05ea56ed03a934d00fe9fbeded4b AS uv

FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

COPY --from=uv /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH

WORKDIR /app

# Dependencies first (cached layer), then the project itself. --frozen fails on a stale
# uv.lock; --no-dev and no --extra keep the image torch-free. PARLANCE_OTEL=true adds the
# light `otel` extra for OpenTelemetry tracing (docs/observability.md), nothing else.
ARG PARLANCE_OTEL=""
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project ${PARLANCE_OTEL:+--extra otel}

# The prompt templates ship inside the package (src/parlance/prompts/). runs/ and
# docs/results/ are relative to the working directory, /app. The editable install keeps
# PROJECT_ROOT (src/parlance/config.py) at /app for the CLI's checkout paths under data/.
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./
COPY docs/results ./docs/results
COPY data/public ./data/public
COPY data/glossary.csv data/translation_memory.csv ./data/
RUN uv sync --frozen --no-dev ${PARLANCE_OTEL:+--extra otel}

# Non-root user with a fixed UID; it owns only runs/ (eval output) and its home
# (PyThaiNLP's data directory).
RUN groupadd --system --gid 10001 parlance \
    && useradd --system --uid 10001 --gid parlance --create-home --home-dir /home/parlance parlance \
    && mkdir -p /app/runs \
    && chown parlance:parlance /app/runs
USER parlance

# No network fetch of LiteLLM's price map at start-up: the bundled copy is used.
ENV LITELLM_LOCAL_MODEL_COST_MAP=True

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# 0.0.0.0 inside the container; docker-compose.yml decides which host interface publishes it.
CMD ["uvicorn", "parlance.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
