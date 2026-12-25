<!-- parlance:languages:start -->
**Languages:** **English** (original) · [ไทย](README.th.md) (translated by Parlance, partly reviewed) · [日本語](README.ja.md) (translated by Parlance, unreviewed) · [Tiếng Việt](README.vi.md) (translated by Parlance, unreviewed)
<!-- parlance:languages:end -->

# Parlance

<p>
  <a href="https://github.com/kkanitin/Parlance/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/kkanitin/Parlance/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/kkanitin/Parlance/actions/workflows/smoke-eval.yml"><img alt="Smoke eval" src="https://github.com/kkanitin/Parlance/actions/workflows/smoke-eval.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-blue.svg"></a>
</p>

**Context-aware translation for regulated industries, with an eval harness that
measures whether the context helps.**

Machine translation without context goes wrong in ways that matter in regulated
work. "Policy" becomes นโยบาย (government policy) instead of กรมธรรม์ (insurance
policy), one term is translated three ways in one document, and a claims letter
comes out in the register of a contract. Parlance gives an LLM what a professional
translator would use (an approved glossary, translation memory, the surrounding
document and the target register) and then **measures** each piece of that context:
chrF against reference translations, term accuracy, cost and latency per
mode, with paired significance tests. It translates Thai↔English from any domain;
insurance is the best-supported one.

**Headline result.** On Thai insurance law (en→th, Claude Sonnet 5.5), the
insurance domain (glossary, translation memory and domain wording) raises chrF
by **+3.3 [+2.6, +4.0]** and term accuracy by **+7 pp [+5, +10]** over the same
model with no domain (paired bootstrap 95% intervals over 311 items, 187 of
them with labelled terms; both significant after Holm correction). Test set: oic v0.2, **LLM-reviewed, not native-reviewed (PAR-42)**.
[Details](docs/results.md#general-domain-vs-insurance).

**[Case study](docs/case-study.md)**: the customer problem, what was built and what
wasn't, the measured outcome and the tradeoffs, in two pages.

![Demo: without context, the approved Thai term for "deductible" is missing; with the glossary and translation memory, it is used](docs/images/demo.gif)

**[5-minute demo](docs/demo.md)**: run it on your own laptop, with or without an API key.

![Eval results page: an ablation run, with the test set's LLM-reviewed note](docs/images/ui/eval-run.jpg)

## Quickstart

Requires [uv](https://docs.astral.sh/uv/). No database needed for a first run.

```bash
uv sync
cp .env.example .env    # then set ANTHROPIC_API_KEY (or any LiteLLM provider key)
uv run parlance translate --mode glossary --glossary-csv data/glossary.csv \
  --from en --to th "The insured must pay the premium before the grace period ends."
```

Add `--dry-run` to see the prompt without calling a model (no key needed). The full
setup with Postgres, the HTTP API and the desktop UI is in
[Using Parlance](docs/usage.md#full-setup).

## What this project demonstrates

Each claim links to its evidence: a committed run with manifest, summary and
comparisons under [`docs/results/`](docs/results/).

- **An eval harness that says whether a difference is real.** Every Δ comes with a
  paired bootstrap interval and a paired randomization test, Holm-corrected
  ([ADR 0006](docs/adr/0006-paired-significance-for-eval.md),
  [how it works](docs/evaluation.md#is-a-difference-real)).
- **An ablation that finds which context feature pays.** Translation memory brings
  the en→th chrF gain (+3.6 [+3.0, +4.4]); the glossary brings terminology (+7 pp
  en→th, +13 pp th→en). Domain wording alone, register, and the text just before the
  segment show no measurable effect
  ([ablation](docs/results.md#which-context-feature-helps-ablation)). That preceding
  text is the older, simpler form of document context, not the `document` mode below.
- **Local vs cloud model.** `qwen3:8b` on one desktop GPU is 17–23 chrF behind
  Sonnet 5.5 into Thai; the glossary closes the terminology gap (47% → 97–98%) but
  not the rest ([local vs cloud](docs/results.md#local-model-vs-cloud-model),
  [local model guide](docs/local-llm.md)).
- **Cost per mode.** Every run reports USD per 1,000 segments; Haiku 5.5 with full
  context costs 15–20× less than Sonnet 5.5 for −0.8 to −3.3 chrF
  ([Haiku vs Sonnet](docs/results.md#cheaper-model-haiku-55-vs-sonnet-55),
  [baseline cost](docs/results.md#baseline-sonnet-55-on-the-insurance-test-set)).
- **Needs-review flagging, measured honestly.** Each segment is flagged with
  reasons; the target of reviewing ~20% of items at a useful recall is **not**
  reached yet ([flagging results](docs/results.md#needs-review-flagging-can-a-reviewer-skip-most-segments)).
- **A second pass, measured and kept opt-in.** An MQM critic (Opus 5.5) flags errors and
  the translation model fixes only those spans. On the insurance set it
  changed 3–7% of segments for no significant chrF gain (+0.6 and +0.2) at 1.5–4.2× the
  cost per segment, so it stays opt-in
  ([critique and refine](docs/results.md#critique-and-refine-is-a-second-pass-worth-its-cost),
  [ADR 0012](docs/adr/0012-critique-and-refine-stays-opt-in.md)).
- **Document-level context, with its cost stated.** The newer `document` mode, the
  default for whole documents, adds a one-call document summary and a window of
  neighbouring segments with the model's own earlier translations. The ablation above
  did not test it. On the insurance sets it raised
  chrF by +0.7 to +5.4 in all four directions (largest into Japanese) at 1.4–1.7× the
  cost per segment. That is over the 1.5× limit set before the run into English, and
  the ADR says so. Pinned defined terms stay opt-in
  ([document context](docs/results.md#document-level-context-summary-defined-terms-neighbouring-segments),
  [ADR 0013](docs/adr/0013-document-mode-for-document-context.md)).
- **Language and domain as plug-ins.** Japanese and Vietnamese were added as
  profiles without changing the core, and general-domain Thai runs with no domain
  data. These sets (ja v0.1, vi v0.1, th-fleurs v0.1) are **unreviewed**
  ([four more directions](docs/results.md#japanese-and-vietnamese-four-more-directions),
  [general domain](docs/results.md#general-domain-vs-insurance)).
- **A review loop that feeds memory.** Approved and corrected translations go back
  into translation memory; writing back half a document lifts chrF on the other
  half by +1.4 to +1.6 ([write-back](docs/results.md#review-write-back)).

## Architecture

```mermaid
flowchart LR
    subgraph Input
        T[Plain text] --> S
        D[PDF / DOCX / scans<br/>Docling · PyMuPDF · python-docx · RapidOCR] --> S
        AV[Audio / video<br/>faster-whisper] --> S
    end
    S[Source adapter<br/>→ Document blocks] --> SEG

    subgraph Pipeline
        SEG[Segment<br/>LanguageProfile] --> GL[Glossary lookup<br/>normalized match + rapidfuzz]
        GL --> TM[Translation memory<br/>pgvector + rapidfuzz]
        TM --> PB[Build prompt<br/>prompts/translate.v1.md]
        PB --> LLM[LLM call<br/>LiteLLM]
        GL -. google mode .-> GT[Google Translate v2]
        LLM --> PC[Post-check<br/>terms hit / missed / forbidden]
        GT --> PC
    end

    PC --> R[TranslationResult<br/>model · latency · tokens · cost · terms]

    PG[(Postgres 16 + pgvector<br/>glossary · translation memory)] --- GL
    PG --- TM
    PR[[Language profiles<br/>th · en · ja · vi]] --- SEG
    PR --- GL
    PR --- PC

    R --> CLI[Typer CLI]
    R --> API[FastAPI POST /translate]
    R --> UI[Desktop UI<br/>htmx]
    R --> EV[Eval harness<br/>chrF · term accuracy · COMET]
```

- **Language profiles** (`src/parlance/profiles/`) are plug-ins: sentence
  splitting, tokenizing, normalizing, term matching, registers (e.g. Thai ครับ/ค่ะ)
  and locale dates (Thai Buddhist-era years). The core never branches on a language code
  ([ADR 0004](docs/adr/0004-language-profiles.md)).
- **Modes** turn context features on one at a time: `plain` → `glossary` → `full`,
  with `google` as an external baseline and leave-one-out modes for ablation.
  Terms are checked in every mode, so modes compare directly.
- **Translation memory** retrieves approved translations of similar segments
  (pgvector cosine + rapidfuzz re-ranking), with a test-data leakage guard so a
  test item never retrieves itself ([details](docs/evaluation.md#measuring-translation-memory)).
- **One prompt template** is shared by all LLM modes, so the only difference
  between two modes is the feature being tested
  ([ADR 0005](docs/adr/0005-one-prompt-template-for-all-modes.md)).

## Documentation

- [Case study](docs/case-study.md): problem, approach, measured outcome, tradeoffs.
- [Using Parlance](docs/usage.md): full setup, HTTP API, domains, desktop UI,
  review loop, needs-review flags, terminology QA, document translation (DOCX, PDF,
  scans) and subtitles from audio and video (both off by default; a setting turns each
  on), development commands.
- [Evaluating translations](docs/evaluation.md): translation memory hit rates,
  ablation study, significance, local models, the public test sets, sizes and
  faster runs.
- [Results](docs/results.md): every measured run, with settings, intervals and how
  to read it.
- [Playbook: onboard a new customer domain](docs/playbook-new-domain.md): intake,
  glossary, translation memory, eval set, baseline and ablation, go/no-go, deploy, each
  step run on a toy domain.
- [Deploying Parlance](docs/deploy.md): one `docker compose up` for Postgres, API and UI
  in a customer's environment. The guide also covers the local-model option for data
  residency and the cost per 1,000 segments.
- [Integrating a local LLM](docs/local-llm.md): Ollama, vLLM or LM Studio, end to end.
- [Tracing with Langfuse](docs/tracing.md): one trace per translation, metadata only
  by default.
- [Data rules and file formats](docs/data-formats.md): what data may enter the repo,
  glossary, memory and test set formats.
- [Dataset review guideline](docs/dataset-review-guideline.md) and the dataset cards
  in [`data/public/`](data/public/).
- [Decisions (ADRs)](docs/adr/).

<a id="checked-by-whom"></a>

## What has been checked, and by whom

I'm a native Thai speaker, not a linguist or a professional translator, and I built
this system. So when I say the Thai reads well, I mean it reads naturally to me as a
Thai reader. It is not an independent or expert review, and it does not validate any
score on this page. For the other directions I rely on automatic scores and LLM judges.

| Direction | Human check | What I claim |
|---|---|---|
| English→Thai | Partial, all by me. I read through all of the Thai README and decided on all 44 entries of the [Thai translationese pack and genre conventions](docs/results.md#the-thai-pack-the-owners-self-review). I also judged several small samples of output, among them ones of [15](docs/results.md#judge-calibration-can-the-l4-judge-be-trusted), [10](docs/results.md#naturalness-rewrite-pass-and-thai-pack-ablation) and [30](docs/results.md#naturalness-the-judge-is-not-trusted-for-enth) items (the last two blind). The test set's references are LLM-reviewed only. | The main focus, measured and partly judged by a native speaker |
| Thai→English | None by a native English speaker | Measured by automatic scores; naturalness judged only by an LLM, not by a person |
| Japanese, Vietnamese | None: I don't read either language | A language can be added without changing the core. Not a quality claim |

## Public test sets

| Set | Languages | Items | Review status |
|---|---|---|---|
| [`oic-insurance-acts` v0.2](data/public/v0.2/README.md) | en↔th, insurance law | 622 | **LLM-reviewed, not native-reviewed** (native spot-check: PAR-42) |
| [`jlt-insurance-acts` v0.1](data/public/ja-v0.1/README.md) | en↔ja, insurance law | 668 | unreviewed |
| [`fleurs-vi-en` v0.1](data/public/vi-v0.1/README.md) | en↔vi, general domain | 694 | unreviewed |
| [`fleurs-th-en` v0.1](data/public/th-fleurs-v0.1/README.md) (th-fleurs) | en↔th, general domain | 698 | unreviewed |

Sources, licences and checksums are in each set's `sources.json`; see
[Public test set](docs/evaluation.md#public-test-set) for sizes and run costs.

## Results

Every measured run, with its settings, 95% intervals and how to read it, is in
[Results](docs/results.md): the Sonnet 5.5 baseline, the ablation, local vs cloud,
Haiku vs Sonnet, general domain vs insurance, Japanese and Vietnamese, review
write-back, terminology QA, speech, needs-review flagging, critique and refine, and document context. Each run's manifest,
summary and comparisons are committed in [`docs/results/`](docs/results/).
## Known limitations

- **No test set is native-reviewed.** oic v0.2 was reviewed by two LLM reviewers
  (Cohen's κ 0.76); the other sets are unreviewed. Read every score as "against
  these references", not as human-judged quality. What a person did check is in
  [What has been checked, and by whom](#checked-by-whom).
- **Needs-review flagging does not yet let a reviewer skip most segments.** Without
  the LLM judge almost every segment is flagged; with it, the flags catch only a
  little more than chance ([results](docs/results.md#needs-review-flagging-can-a-reviewer-skip-most-segments)).
- **Insurance is the only domain with data.** Other text translates with no glossary
  or memory; adding a domain needs a glossary and approved translations
  ([ADR 0010](docs/adr/0010-general-domain-translation.md), [playbook](docs/playbook-new-domain.md)).
- Some models accept only `temperature=1`. LiteLLM drops the unsupported
  parameter, so those runs are not deterministic, and even at temperature 0 the
  cloud model's outputs vary between runs (differences under about 1 chrF are
  noise). The requested temperature is recorded in each run manifest.
- Thai sentence splitting (PyThaiNLP `crfcut`) can over-split long legal clauses.
  All segments go to the model in one call to limit the damage. Measured on six
  public OIC Thai PDFs (PyMuPDF blocks, 2026-11-09): 15–39% of blocks have a
  segment under 12 characters, against about 1.6% for two English acts. Document
  translation counts these per document (`short_segments` in the report).
- PDF input is tested on synthetic fixtures (`tests/fixtures/documents/`,
  English and Thai, headings, numbered clauses, a table). The PyMuPDF fallback
  runs in the offline suite; the Docling path runs with `uv run pytest -m
  docling` after `uv sync --extra docs` (not in CI). Without Docling, a PDF
  has no headings or table structure, only text blocks and numbered clauses.
- Scanned PDFs and page images need the `ocr` extra and are read in Thai or
  English only. Without it, a PDF with no text layer is refused, and scanned
  pages inside a text PDF are listed as unread. OCR layout is a geometry
  heuristic (see [Translate a document](docs/usage.md#translate-a-document)).
  Docling's layout model can join neighbouring Thai clauses into one block;
  their text and numbers are kept, in order.
- Changing `PARLANCE_EMBEDDER` needs a re-import of translation memory (vectors are
  stored per embedder), and reviewed entries must be written again too.
- Japanese and Vietnamese work in the CLI, API and eval, but the desktop UI's
  language pairs, the CLI's `--to th` default and the speech sample are still
  Thai/English, and `[n]` output numbering is parsed in ASCII only (not full-width
  `［１］`). See [ADR 0004](docs/adr/0004-language-profiles.md).
- **No authentication, TLS or per-user access control, by design.** The API and UI bind
  to loopback by default; a deployment puts them behind the customer's reverse proxy,
  VPN or SSO gateway ([Deploying Parlance](docs/deploy.md#ports-and-access)). The
  desktop UI is not deployed anywhere.

## Licence

The code is released under the [MIT License](LICENSE). That licence covers the code
only. The data under [`data/public/`](data/public/) keeps the terms of its source
(Thai insurance law from OIC, Japanese Law Translation, FLEURS and FLoRes), as recorded
in each set's `sources.json`, or in its `README.md` for the speech sample.

Bundled third-party files keep their own licences: the IBM Plex and Noto Sans Thai fonts
are under the SIL Open Font License (`OFL.txt` next to each), and htmx is under the
Zero-Clause BSD licence.
