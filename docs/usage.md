# Using Parlance

How to run Parlance day to day: the full setup with Postgres, the HTTP API, domains,
the desktop UI, the review loop, needs-review flags, terminology QA and subtitles.
The short version is the [quickstart](../README.md#quickstart) in the README.

- [Full setup](#full-setup)
- [Domains](#domains)
- [Desktop UI](#desktop-ui)
- [Review loop](#review-loop)
- [Confidence and needs-review flags](#confidence-and-needs-review-flags)
- [Check existing translations](#check-existing-translations)
- [Audio and video (subtitles)](#audio-and-video-subtitles)
- [Development](#development)

Measuring quality is in [Evaluating translations](evaluation.md), tracing in
[Tracing with Langfuse](tracing.md), and file formats in
[Data rules and file formats](data-formats.md).

## Full setup

Requires [uv](https://docs.astral.sh/uv/) and Docker.

```bash
uv sync                                  # Python 3.12 + core deps (no torch)
cp .env.example .env                     # add ANTHROPIC_API_KEY or another LiteLLM provider key

docker compose up -d                     # Postgres 16 + pgvector; the migrate service applies Alembic
uv run parlance glossary import data/glossary.csv   # both directions; --one-way to opt out
uv run parlance memory import data/translation_memory.csv   # approved pairs; both directions

# Translate (add --dry-run to see the prompt without calling a model)
uv run parlance translate --mode glossary --from en --to th \
  "The insured must pay the premium before the grace period ends."

# Compare modes on the smoke set → runs/<timestamp>/{results.jsonl,summary.md,comparisons.json,manifest.json}
uv run parlance eval --set tests/fixtures/smoke.jsonl --modes plain,glossary,full
# Measure each context feature separately (see docs/evaluation.md, "Ablation study")
uv run parlance eval --set tests/fixtures/smoke.jsonl --ablation

# HTTP API (same pipeline as the CLI)
uv run uvicorn parlance.api.app:app --reload
curl -X POST localhost:8000/translate -H 'content-type: application/json' \
  -d '{"text": "Your claim has been received.", "source_lang": "en", "target_lang": "th",
       "mode": "full", "register": "polite_spoken_female"}'
```

Without Postgres: pass `--glossary-csv data/glossary.csv` to `translate` or
`eval`, plus `--memory-file data/translation_memory.csv` for translation memory
(with `--glossary-csv` alone, `full` mode runs without memory examples).
`translate --dry-run` prints how many memory examples were retrieved, and the
prompt shows them.

## Domains

A domain selects the glossary terms, translation memory examples and register
wording a translation uses (ADR 0010).

- **Default.** A request that names no domain uses `insurance`, the
  best-supported domain.
- **No domain.** For text from other areas, pass an empty domain: `--domain ""`
  on the CLI, `"domain": null` or `""` in the API, or "No domain" in the UI.
  The translation then uses no glossary or memory and neutral register wording.
  Any other name works too; it uses whatever data that domain has.
- **Adding a domain** needs no code (the full onboarding, from intake to go/no-go,
  is in the [new-domain playbook](playbook-new-domain.md)):
  1. Import a glossary and translation memory whose `domain` column has the new
     name (`parlance glossary import`, `parlance memory import`). The UI's
     domain picker lists it from the data.
  2. Optionally, add `domain_instructions={"<name>": "<instruction>"}` to the
     register options in `src/parlance/profiles/` for domain-specific wording,
     as insurance does with "as in insurance policy wording".

## Desktop UI

Translators and reviewers can use Parlance without a terminal. The UI is a set
of pages served by the same FastAPI app as the API, built on the same calls
(ADR 0009). It runs locally and is not deployed anywhere.

```bash
uv sync --extra ui                       # adds pywebview (Edge WebView2 on Windows)
uv run parlance ui                       # opens a desktop window; close it to stop the server
uv run parlance serve                    # or: the same pages in any browser at http://127.0.0.1:8000/ui
```

`parlance ui` starts the app on a free localhost port and opens `/ui` in a
native window. `parlance serve` needs no extra. Both use your `.env` like the
CLI: translation needs a model key, and saving reviews needs Postgres
(`docker compose up -d`), as does terminology QA (it reads the glossary from
there). Eval results need neither.

| Page | What it does |
|---|---|
| **Translate** | Paste Thai or English text, pick the direction, domain and mode, and see the translation with the context it used: glossary terms found (and whether the output used them), translation memory examples and warnings. |
| **Review** | Load a sheet in the `parlance review import` format (CSV or JSONL) and go through it one segment at a time: approve, correct or skip. Approved and corrected segments are written to translation memory with your name as reviewer. |
| **Terminology QA** | Check an existing translation against the glossary, without translating again. Paste a source and target, or upload a pairs file in the `parlance qa --file` format (CSV or JSONL, up to 500 pairs). Each glossary term is marked in both texts: found, missing or wrong term used, with missing terms listed next to the target. A term matched fuzzily or inside a longer word ("license" in "licensed") is marked where it was matched and flagged as a loose match, so you can spot a false match. A batch shows the summary and only the pairs with a problem, and **Download report (CSV)** gives one row per term found (`pair_id`, `direction`, `source_term`, `approved_term`, `status`, `wrong_variant`). Same check as `parlance qa` and `POST /qa` (see [Check existing translations](#check-existing-translations)). |
| **Eval results** | Browse finished eval runs, both the committed write-ups in `docs/results/` and your local `runs/`. Each run shows the scores per mode and the difference vs `glossary`, plus the feature contribution table with 95% intervals and significance, cost and tokens. The tables use the same cells as the run's `summary.md`. You can open any test item to compare its source, reference and each mode's output. The test set's review status is shown on every page: v0.2 is LLM-reviewed, not native-reviewed. Read-only: the page never starts a run. |

![Eval results: an ablation run with the LLM-reviewed note](images/ui/eval-run.jpg)

![Feature contribution with intervals and significance](images/ui/eval-contribution.jpg)

![One test item: Thai source and English reference wrap cleanly](images/ui/eval-item-thai.jpg)

Thai renders with the Windows Thai font (Leelawadee UI, then Noto Sans Thai,
Sarabun or Tahoma). Lines break at word boundaries using the browser's Thai
dictionary, so words are not split. The UI never logs source or target text,
the same rule as tracing: errors are logged by type only.

## Review loop

Approved and corrected translations go straight back into translation memory,
so later translations of the same or similar segments use them as examples.
Nothing is written automatically: only an explicit **approve** (the machine
output is right) or **correct** (here is the right translation) decision is.

```bash
# One segment (both commands take --from/--to, --from-locale/--to-locale, --domain, --request-id)
uv run parlance review approve "Your claim has been received." \
  --target "เราได้รับการเรียกร้องค่าสินไหมทดแทนของท่านแล้ว" --reviewer reviewer-1
uv run parlance review correct "The policy lapses." --target "กรมธรรม์สิ้นผลบังคับ" \
  --machine-output "กรมธรรม์หมดอายุ" --reviewer reviewer-1

# A reviewed sheet (.csv or .jsonl); options fill blank columns
uv run parlance review import reviewed.csv --reviewer reviewer-1 --from en --to th
```

A sheet has the columns `source_text`, `machine_output`, `target_text` (the
approved or corrected translation), `action` (`approve`, `correct`, `skip` or
blank) and optionally `reviewer`, `source_lang`, `target_lang`,
`source_locale`, `target_locale`, `domain` and `request_id`.

- A row nobody decided on (blank `action` and blank `target_text`, or
  `action=skip`) is **skipped, never approved**.
- With a blank `action`, a target equal to the machine output counts as
  approved and a different one as corrected.
- The command prints approved, corrected (new or updated), skipped and
  rejected counts, and lists the skipped and rejected rows by line number.
- Valid rows are written even when others are rejected; the exit code is
  then 1.

Over HTTP, `POST /review` takes the same fields for 1–500 segments and returns
one result per segment (`written`, `updated`, or `rejected` with a reason):

```bash
curl -X POST localhost:8000/review -H 'content-type: application/json' -d '{"segments": [
  {"action": "correct", "source_text": "The policy lapses.", "target_text": "กรมธรรม์สิ้นผลบังคับ",
   "machine_output": "กรมธรรม์หมดอายุ", "source_lang": "en", "target_lang": "th",
   "reviewer": "reviewer-1", "request_id": "req-42"}]}'
```

How reviewed translations are stored:

- **Provenance:** each entry is stored with origin `reviewed` and records the
  reviewer, the time, approved or corrected, the machine output and the
  request id.
- **No duplicates:** reviewing the same source segment again (same direction,
  locales and domain) replaces the earlier review.
- **Corrections win:** a reviewed entry outranks an imported entry with the
  same source text, so a correction takes effect at once.
- **One direction only:** only the reviewed direction is stored. `memory
  import` adds the reverse, but a reverse entry could not be replaced after a
  later correction.
- **Postgres only:** reviews are written to Postgres. A `--memory-file`
  memory exists only for one command, so a review written there would be
  lost.

`parlance eval-write-back` measures the effect (see
[Review write-back](results.md#review-write-back)).

## Confidence and needs-review flags

Every translation marks each segment as safe or "needs review", so a reviewer can
check only the flagged ones (PAR-45). `translate --json`, `POST /translate` and eval
`results.jsonl` carry, per segment (`segment_signals`):

- **Signals** (no extra model call): the segment's own translation, its glossary terms
  missed or replaced by a forbidden variant, its best translation memory match score
  and count (memory feature only), and warnings (numbering lost, transcription).
- **Quality estimate** (optional, `--quality-estimate` or
  `PARLANCE_QUALITY_ESTIMATE=true`): an LLM judge rates each segment 0–1 with a short
  reason, in one extra call per translation. Use a judge other than the translator
  (`PARLANCE_JUDGE_MODEL`, e.g. Haiku 5.5, about $0.24 per 1,000 items). Its cost is in
  `usage` and, separately, `quality_usage`. Why an LLM judge rather than COMET-QE:
  [the spike](results/2026-11-10-qe-spike-oic-v0.2/README.md).
- **Decision:** `confidence` (0–1), `needs_review` and `reasons`, plus a document-level
  `review` count (`flagged` of `total`).

How the decision is made (`parlance.quality.confidence`):

- A missed glossary term, a forbidden variant, lost numbering, a distrusted
  transcription or an output much longer than the source (or with added markdown)
  **always** flags the segment (confidence 0).
- Otherwise confidence is the quality estimate, or 0.5 without one; a translation
  memory match can only raise it. Below the threshold (`--review-threshold`, the
  request's `review_threshold`, default `PARLANCE_REVIEW_THRESHOLD=0.7`) the segment
  needs review.
- So **without the quality estimate or a memory match, every segment needs review**:
  with no signal there is no reason to skip one.

```bash
uv run parlance translate --mode full --quality-estimate --memory-file data/translation_memory.csv \
  --glossary-csv data/glossary.csv "The insured must pay the premium. Read your policy."
# ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย โปรดอ่านกรมธรรม์ของท่าน
# [full | claude-sonnet-5-5 | 1641 ms | 876+318 tokens | $0.00173]   (tokens and cost include the judge)
# [terms hit: ['ins-001', 'ins-005', 'ins-004'] missed: - forbidden: -]
# review: 0 of 2 segments need a human (confidence below 0.70)
```

A flagged segment is listed under the count with its confidence and reasons, e.g.
`segment 2 (0.00): missed term ins-001`.

## Check existing translations

Terminology QA checks translations you already have, human or machine, against
the approved glossary. It makes no model call. For each glossary term found in
the source, the report says whether the target uses the approved term (**hit**
or **missed**) and which **forbidden variant** it uses, if any. Lookup and
check are the pipeline's own, so the result equals the post-check `translate`
reports for the same target text.

```bash
# One pair (--json prints the full report)
uv run parlance qa --from en --to th --glossary-csv data/glossary.csv   "The insured must read the policy." "ผู้เอาประกันภัยต้องอ่านนโยบาย"
# en-GB->th-TH | 1 segments | 2 terms | term accuracy 50%
#   hit     ins-001  insured → ผู้เอาประกันภัย
#   missed  ins-004  policy → กรมธรรม์  forbidden: นโยบาย

# A batch (.csv or .jsonl) → runs/<timestamp>-qa/{results.jsonl,summary.md,summary.json}
uv run parlance qa --file pairs.jsonl --glossary-csv data/glossary.csv
```

A pairs file has the columns `id`, `source` (or `source_text`), `target` (or
`target_text`, or `reference`, so an eval test set can be checked as is) and
optionally `direction` (`en->th`, `en-th` or `en-GB->th-TH`) or `source_lang`
and `target_lang`, plus `source_locale`, `target_locale` and `domain`. The
`--from`/`--to`/`--domain` options fill blank values. A bad file is rejected
before any pair is checked, with the file and line. `summary.md` gives the
term accuracy (micro-averaged, as in eval), per direction, the forbidden
variants found and the terms missed most often. Without `--glossary-csv` the
glossary is read from Postgres.

Over HTTP, `POST /qa` takes one pair and returns its report. With
`{"pairs": [...]}` (1–500 pairs) it returns a report per pair plus the summary:

```bash
curl -X POST localhost:8000/qa -H 'content-type: application/json'   -d '{"source_text": "The insured must read the policy.", "target_text": "ผู้เอาประกันภัยต้องอ่านนโยบาย",
       "source_lang": "en", "target_lang": "th", "domain": "insurance"}'
```

An unknown language returns 422. If the glossary database is down, the
response is 503. Error details never contain pair text.

The **Terminology QA** page in `parlance ui` runs the same check from a form or
an uploaded pairs file, with each term marked in the text and a CSV report to
download (see [Desktop UI](#desktop-ui)).

A term counts as missed only against the approved glossary, so a legitimate
synonym in the target shows up as a miss. See
[Terminology QA on the human references](results.md#terminology-qa-on-the-human-references)
for a run on the public test set.

## Audio and video (subtitles)

Parlance can transcribe a recording and translate it into subtitles that keep
the original timings. Speech-to-text runs locally with
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) (CTranslate2, no
torch), so the audio never leaves the machine. Only the transcript text goes
to the translation model, and that model can be local too.

```bash
uv sync --extra audio                          # faster-whisper + PyAV
uv run --extra audio parlance download-speech-models   # optional: fetch th,en models now
uv run --extra audio parlance translate-media call.mp4 --from th --to en --format both
# → call.en.srt, call.en.vtt, call.en.transcript.txt (source, translation, warnings per cue)
```

- **Formats.** Audio: `.wav .mp3 .m4a .flac .ogg .opus .aac .wma`. Video:
  `.mp4 .mov .mkv .webm .avi .m4v`, which needs `ffmpeg` on `PATH` to extract
  the audio. Output: SRT, WebVTT or both, plus a plain-text transcript.
- **Models.** Thai: Thonburian Whisper medium
  (`Vinxscribe/biodatlab-whisper-th-medium-faster`). English: Whisper
  `large-v3-turbo`. They download from Hugging Face on first use. Override
  them with `PARLANCE_SPEECH_TO_TEXT_MODELS='{"th": "large-v3"}'`. To keep
  models offline, set `PARLANCE_SPEECH_TO_TEXT_MODELS_DIR` and run
  `download-speech-models` once. `PARLANCE_SPEECH_TO_TEXT_DEVICE` is `auto`,
  `cpu` or `cuda`.
- **Translation.** Cues are translated a few at a time (`--window`), so each
  cue's neighbours are context; `--mode full` also passes the previous cues.
  `--mode`, `--model`, `--glossary-csv` and `--memory-file` work as in
  `translate`.
- **Timings are never changed.** A cue's translation stays on that cue's
  times; cues are never split or merged. Lines wrap at 42 visible characters
  for English and 35 for Thai (Thai vowel and tone marks don't count).

**Limits**

- The Thai default model is a third-party CTranslate2 conversion of
  Thonburian Whisper and is not pinned to a revision. PAR-89 recommended
  converting it ourselves; until then, pin it with
  `PARLANCE_SPEECH_TO_TEXT_MODELS_DIR`.
- Whisper can return long segments (one test clip gave a 16 s cue that needed
  four lines). A cue over two lines is flagged in the transcript, not split.
- Repeated text (a Whisper failure mode) is flagged per cue in the
  transcript, not removed. A cue whose translation call fails keeps its
  source text and is marked "not translated".
- No speaker labels, and no burned-in subtitles.
- Quality is measured on read speech only; see
  [Speech: transcription vs translation](results.md#speech-transcription-vs-translation).

## Development

```bash
uv run pytest                    # unit tests; any non-loopback network access fails the test
uv run pytest -m integration     # needs docker compose up
uv run pytest -m local_llm       # needs a local LLM server (see docs/local-llm.md)
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pre-commit install
```

Optional extras pull in torch: `uv sync --extra docs` (Docling),
`--extra embed` (BGE-M3), `--extra comet` (COMET metric).
