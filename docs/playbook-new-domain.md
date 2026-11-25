# Playbook: onboard a new customer domain

How to take Parlance to a new customer's domain: collect their terminology and approved
translations, load them, build a held-out test set, measure whether the context helps,
and decide whether to roll out. Parlance was built for insurance; nothing in it is
insurance-specific except the data ([ADR 0010](adr/0010-general-domain-translation.md)).
A domain is a plain name in the data's `domain` column, so onboarding one needs no code.
The [case study](case-study.md) shows what these steps measured on the insurance domain.

Every step below is run on a toy domain, `logistics` (English↔Thai shipping terms),
whose files are in [`tests/fixtures/logistics_domain/`](../tests/fixtures/logistics_domain/README.md).
They are synthetic and tiny (8 terms, 6 approved pairs, 8 test items), so the numbers
they give mean nothing. They are there so every command here is known to work:
`tests/unit/test_playbook_new_domain.py` runs each `uv run parlance` line in this file's
`bash` blocks against them (with a fake model, offline), and
`tests/integration/test_playbook_new_domain.py` runs the two Postgres imports. For a real
customer, replace `tests/fixtures/logistics_domain/` with the customer's files and
`logistics` with their domain name.

A second worked example runs on real text: the `software-docs` domain, which translates
Parlance's own README into Thai, Japanese and Vietnamese. Its
[domain card](../data/domains/software-docs/README.md) records each step, including why
steps 4–6 are not run on a page with no reference translations.

Steps: [1. Intake](#1-intake) · [2. Glossary](#2-glossary) ·
[3. Translation memory](#3-translation-memory) · [4. Eval set](#4-eval-set) ·
[5. Baseline and ablation](#5-baseline-and-ablation) · [6. Go/no-go](#6-gono-go) ·
[7. Deploy](#7-deploy)

## 1. Intake

Ask the customer for five things. Each one becomes a specific file or setting:

| Ask for | Becomes | Step |
|---|---|---|
| **Approved terminology**: term lists, style guides, words they never want used | Glossary CSV: `source_term`, `target_term`, `forbidden_variants` | [2](#2-glossary) |
| **Past approved translations**: bilingual documents a reviewer signed off | Translation memory CSV/JSONL, and the pool the test set is drawn from | [3](#3-translation-memory), [4](#4-eval-set) |
| **Sample documents** like the ones Parlance will translate (formats, length, layout) | A check that `translate --file` reads them (PDF, DOCX, plain text); the test set's document mix | [4](#4-eval-set) |
| **Register rules**: formal or polite, written or spoken, particles, how to address the reader | The request's `register` (per target language, e.g. Thai `formal_written`, `neutral`); optional domain wording in the language profile | below |
| **Data-handling constraints**: may text leave their network, which model providers are allowed, retention, who may see logs | The model choice (cloud or [local LLM](local-llm.md)), tracing settings, where their data is kept | below and [7](#7-deploy) |

Also ask who will review translations and how many segments a week they can review.
That number is the human-review budget in [step 6](#6-gono-go).

**Register.** Each target profile has a fixed set of registers (`parlance translate
--help` lists the option; the ids are in `src/parlance/profiles/`). If the customer's
rule is more specific than the register's wording, add
`domain_instructions={"<domain>": "<complete instruction>"}` to that register option in
the target profile, as insurance does with "as in insurance policy wording". That is the
only step that touches code, and it is optional: without it the neutral wording is used.

**Data handling.** Customer documents never go into this repository
([data rules](../agent/docs/data-rules.md)). Keep them in the customer's environment,
or under the git-ignored `data/raw/` while working locally. If text may not leave their
network, run a [local model](local-llm.md) and leave Langfuse tracing off, or keep
`PARLANCE_TRACE_CONTENT=false` (the default) so traces carry counts and costs but no
text ([tracing](tracing.md)).

## 2. Glossary

One CSV row per term and direction. The format is in
[data formats](data-formats.md#file-formats):

```text
term_id,source_lang,target_lang,source_locale,target_locale,domain,source_term,target_term,forbidden_variants,notes
log-004,en,th,,th-TH,logistics,freight,ค่าระวาง,ค่าขนส่ง,ค่าขนส่ง is any transport charge
```

- Give every term a stable `term_id` with a domain prefix (`log-004`). Test items label
  their expected terms by id, and the reverse direction is `log-004~rev`.
- `forbidden_variants` (pipe-separated) are wrong translations the customer has seen and
  wants caught: a missed term or a forbidden variant always flags the segment for review.
- Write one direction; the import stores the reverse too (`--one-way` to opt out).
  Forbidden variants are not reversed.

Check the glossary on the customer's own approved translations before any model call.
Terminology QA needs no model and no database:

```bash
uv run parlance qa --domain logistics --glossary-csv tests/fixtures/logistics_domain/glossary.csv --from en --to th "Freight is payable by the consignee on arrival." "ผู้รับตราส่งต้องชำระค่าขนส่งเมื่อสินค้ามาถึง"
```

It reports `log-004` missed with the forbidden ค่าขนส่ง. On a batch of approved pairs
(`parlance qa --file pairs.csv`), a term that is often "missed" in text the customer
already approved usually means the glossary entry is wrong or too narrow, not the
translators. Fix those before going on.

Then load it into Postgres for the API and UI (with `docker compose up -d --build postgres migrate` running). The
UI's domain picker lists `logistics` from then on:

```bash
uv run parlance glossary import tests/fixtures/logistics_domain/glossary.csv
```

Without Postgres, pass `--glossary-csv` to `translate`, `eval` and `qa` instead, as
every other command here does.

Building the glossary by hand is the slow part of onboarding. If the customer already
has approved translations (the pairs that become translation memory in step 3), start
from candidates proposed from them instead. It reads files only, with no model and no
database:

```bash
uv run parlance glossary extract tests/fixtures/logistics_domain/translation_memory.csv --from en --to th --domain logistics --glossary-csv tests/fixtures/logistics_domain/glossary.csv --id-prefix log --min-count 2 --out runs/logistics-candidates.csv
```

It writes a glossary CSV with an empty `decision` column and evidence per row: how
many pairs have the source term and how many also have the target term, other
translations seen, and an example pair. `--glossary-csv` passes the current glossary:
terms it already has are skipped, a term it translates differently is a conflict that
keeps the existing `term_id` (and shows the current target in `existing_target`), and new
ids continue after its highest `log-` number. Without it, new ids start at `log-001` and
an import would overwrite the entries that already have those ids.

**A person decides every row:** set `decision` to `accept` or `reject`, fix the terms
where needed, and add `forbidden_variants`. Then import it with `parlance glossary
import runs/logistics-candidates.csv`. Only accepted rows are stored, and a file with an
undecided row is refused.

The toy domain has only 6 pairs, hence `--min-count 2` (the default is 3). Of its
candidates, carrier and customs clearance are already in the glossary and skipped, and
goods → สินค้า is new (`log-009`). The other two rows show why review is needed:
consignee and bill of lading always occur in the same two pairs, so their Thai terms
come back swapped. Both rows are conflicts (`log-001` and `log-003`) whose
`existing_target` shows the right term, so reject them. On the public insurance data, the
top 100 candidates hold 64% of the glossary's terms, and 27 of the top 50 are usable
terms (an LLM labelled them, not a native speaker). See [results](results.md#glossary-candidate-extraction).

## 3. Translation memory

Approved segment pairs, one row per direction, CSV or JSONL
([format](data-formats.md#file-formats)). `origin` is `public` or `synthetic` in this
repository; in a customer environment use what their records call it. Load it:

```bash
uv run parlance memory import tests/fixtures/logistics_domain/translation_memory.csv
```

Re-importing the same rows adds nothing. Without Postgres, pass `--memory-file`.

**Choose the embedder before importing.** Memory search embeds each source text with
`PARLANCE_EMBEDDER`, and every stored vector records the embedder that made it:

```dotenv
PARLANCE_EMBEDDER=hashing   # default: character trigrams, torch-free, fast; matches near-identical wording
# PARLANCE_EMBEDDER=bge-m3  # semantic; needs `uv sync --extra embed` and a few GB; matches paraphrases
```

`hashing` finds segments that share most of their wording, which suits contracts and
forms full of repeated clauses. `bge-m3` also finds paraphrases, at the cost of the
`embed` extra and slower imports. **Changing the embedder means importing the memory
again**: search only compares vectors from the same embedder, so after a switch the old
rows are not found until they are re-imported. `PARLANCE_MEMORY_MIN_SCORE` (default 0.5)
and `PARLANCE_MEMORY_LIMIT` (3 examples) decide what reaches the prompt.

See what a translation will get before paying for a call. `--dry-run` prints the prompt,
the terms found and the memory examples with their scores:

```bash
uv run parlance translate --dry-run --mode full --domain logistics --glossary-csv tests/fixtures/logistics_domain/glossary.csv --memory-file tests/fixtures/logistics_domain/translation_memory.csv --from en --to th "The carrier shall deliver the container to the consignee."
```

## 4. Eval set

A small held-out test set, built from approved translations the memory does **not**
contain. Without it there is nothing to decide rollout on. The format is
[test set JSONL](data-formats.md#file-formats): one item per segment and direction, with
the reference translation, the register and `expected_terms` (glossary `term_id`s, with
`~rev` for the reverse direction).

- **Size.** At least 50 items per direction. Below 50 paired items, every comparison
  carries a small-sample note and its interval is wide. Take items from several
  documents, and include the document types the customer will actually send.
- **Held out.** No test source may be in the translation memory. The eval also excludes
  an item's own source from memory search (`LEAKAGE_RULE`), but a near-copy in memory
  still inflates `full`. Split by document, not by sentence.
- **Licence.** Record where every item came from and what allows its use. For a public
  set in this repository that is `sources.json` (URL, sha256, licence) and a dataset
  card, built by `parlance dataset build` ([data rules](../agent/docs/data-rules.md)).
  A customer's set stays in their environment, with the same facts in a card next to it.
- **Review status.** Every item carries `review_status` (`pending`, `approved` or
  `fixed`), and the set as a whole says who reviewed it: a native reviewer, an LLM, or
  no one. Say it next to every result. Insurance's own set (oic v0.2) is LLM-reviewed,
  not native-reviewed; the toy set here is `pending`. The process is in the
  [dataset review guideline](dataset-review-guideline.md).

The toy set is [`test_set.jsonl`](../tests/fixtures/logistics_domain/test_set.jsonl):
6 en→th and 2 th→en items, synthetic, unreviewed.

## 5. Baseline and ablation

Compare the three modes: `plain` (no context), `glossary` (terms only) and `full` (terms,
memory, domain, register and document context). Add `--no-domain full` to also run
`full` with no domain at all, which asks whether the customer's data beats translating
with none:

```bash
uv run parlance eval --set tests/fixtures/logistics_domain/test_set.jsonl --modes plain,glossary,full --no-domain full --glossary-csv tests/fixtures/logistics_domain/glossary.csv --memory-file tests/fixtures/logistics_domain/translation_memory.csv
```

Then measure each feature of `full` separately. `--ablation` runs `glossary`, `full`
and `full` minus each feature (seven modes, so items × 7 model calls; the count is
printed before it starts):

```bash
uv run parlance eval --set tests/fixtures/logistics_domain/test_set.jsonl --ablation --glossary-csv tests/fixtures/logistics_domain/glossary.csv --memory-file tests/fixtures/logistics_domain/translation_memory.csv
```

Each run writes `runs/<run id>/` with `summary.md`, `comparisons.json`, `results.jsonl`
and `manifest.json`, and appears on the UI's results page. Read the paired intervals,
not the raw scores ([ADR 0006](adr/0006-paired-significance-for-eval.md),
[how to read them](evaluation.md#is-a-difference-real)):

- `+1.8 [+0.4, +3.1] *` is the difference on items both modes translated, its 95%
  paired bootstrap interval, and `*` for p < 0.05 after Holm correction. An interval
  that includes 0 is not evidence of a gain, however large the point estimate.
- Every interval compares two modes on the same items. **Difference vs `glossary`**
  has a row per mode: the `full` row is what memory, domain, register and context add
  on top of the glossary; the `plain` row is plain minus glossary, so flip its sign to
  read what the glossary adds over no context. **Domain** (from `--no-domain`) compares
  `full` with `full-no-domain`: whether the customer's glossary, memory and wording
  beat none. **Feature contribution** (from `--ablation`) says what each feature adds
  given the others; the contributions overlap and do not add up to the total.
- Run it on the model the customer will use, since a smaller model can gain more from
  context. Cost and latency per mode are in the same table.

On the toy set the run only proves the commands work: 8 items, a fake model in the
test, and a small-sample note on every comparison.

## 6. Go/no-go

Decide on the customer's eval set, with their model, and write down which run the
decision used.

**Go** when all of these hold for every direction that will ship:

1. **The customer's data helps.** In the **Domain** table, `full` beats
   `full-no-domain` on term accuracy with an interval above 0, and its chrF interval
   is above 0 or at least does not lie below it. This is the rollout question: does
   translating with their glossary, memory and wording beat translating with none? If
   not, the data is not adding anything yet: go back to steps 2–3.
2. **The glossary is followed.** In **Difference vs `glossary`**, the `plain` row's
   term accuracy is below 0 (the glossary adds terms), and `full` has no more
   forbidden variants than `glossary` in the main table. Terminology is usually what
   the customer asked for.
3. **`full` is worth its cost over `glossary`.** The `full` row's chrF interval is
   above 0, or at least has a lower bound the customer accepts (for example, no worse
   than −1 chrF, about the size of run-to-run noise on a cloud model); if `full` adds
   nothing, `glossary` is the cheaper mode to ship.
4. **Cost and latency** per item, from the main table, fit the customer's volume.

For insurance, this held on oic v0.2: the domain raised chrF by +3.3 [+2.6, +4.0] and
term accuracy by +7 pp [+5, +10] over no domain on en→th
([results](results.md#general-domain-vs-insurance); LLM-reviewed references, not
native-reviewed).

**No-go, or not yet**, when term accuracy does not improve (check the glossary against
the misses in `results.jsonl`), when chrF drops with an interval below 0, or when the
eval set is under 50 items per direction (collect more first). Drop a feature only if
its ablation contribution is not significant **and** it costs noticeably more; a
contribution that includes 0 on a small set is not proof that it does nothing.

**Human-review budget.** Every translated segment is marked `needs_review` or not
([how](usage.md#confidence-and-needs-review-flags)). Measure what share would be flagged,
and how many bad translations the flags catch, on the eval set with the quality estimate
(an LLM judge, one extra call per translation) switched on:

```bash
uv run parlance eval --set tests/fixtures/logistics_domain/test_set.jsonl --modes full --quality-estimate --glossary-csv tests/fixtures/logistics_domain/glossary.csv --memory-file tests/fixtures/logistics_domain/translation_memory.csv
uv run parlance eval-flagging runs/<run-id>
```

`eval-flagging` needs no model call: it re-decides the stored signals at several
thresholds and writes `flagging.md`, with the items flagged and the bad items caught at
each. The flagged share at the chosen threshold, times the customer's weekly volume, is
the review workload; compare it with the budget from intake. Choose the threshold on
some items and report it on the rest with `--tune-set`.

Set expectations from what was measured, not from a target. On insurance (oic v0.2,
LLM-reviewed), without the judge 99% of items were flagged, so everything gets reviewed.
With the judge at threshold 0.85, 24% were flagged and they caught 32% of the bad items,
only a little better than a random 24%
([results](results.md#needs-review-flagging-can-a-reviewer-skip-most-segments)). So
plan for a reviewer to read every segment at first. Flags still help as a priority
order, and their reasons point at concrete problems: a term not used, lost numbering,
extra text. Approved and corrected translations go back into memory through the review
loop ([review loop](usage.md#review-loop)), so the memory grows with use.

## 7. Deploy

[Deploying Parlance](deploy.md) runs the API, UI and Postgres in the customer's
environment with one `docker compose up`, including the
[local-model option](deploy.md#data-residency-option-local-model) for text that may not
leave their network. Before go-live:

- Import the glossary and memory (steps 2–3) into the customer's Postgres with the
  embedder chosen in step 3.
- Set the default model, and the judge and review threshold chosen in step 6
  (`PARLANCE_QUALITY_ESTIMATE`, `PARLANCE_JUDGE_MODEL`, `PARLANCE_REVIEW_THRESHOLD`).
- Keep the eval set and the go/no-go run with the customer's records, and rerun step 5
  when the glossary, memory or model changes.
