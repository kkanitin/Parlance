# oic-insurance-acts v0.2: public Thai↔English insurance test set (reviewed)

A test set for measuring Parlance on real, public Thai↔English insurance text:
the **Life Insurance Act B.E. 2535 (1992)** in Thai with the Office of
Insurance Commission's (OIC) English translation, aligned section by section.
Translation memory comes from two other documents (the No. 4 amending Acts),
never from the test document.

> **Status: reviewed by an LLM, not by a native speaker.** v0.2 is v0.1 after
> a full review of every item: no item is `pending`. The two reviewers were
> ChatGPT sessions (`chatgpt-a`, `chatgpt-b`; exact model version not
> recorded) following the [review guideline](../../../docs/dataset-review-guideline.md),
> with disagreements settled by the dataset owner. A native-speaker review is
> still the stronger claim: treat these labels as LLM-checked. See [Review](#review).

## Files

| File | Content |
|---|---|
| `sources.json` | Manifest: every source file's URL, sha256, licence basis, split, extraction filters and excluded sections. |
| `test_set.jsonl` | 622 items: 311 en→th and 311 th→en (format in the main README). |
| `glossary.csv` | 28 draft en→th terms (`pub-001` … `pub-028`); `glossary import` also stores the reverse (`~rev`). |
| `translation_memory.csv` | 59 approved pairs (en→th; `memory import` also stores th→en), `origin: public`. |
| `build_report.json` | What the v0.1 build aligned, kept and dropped, with reasons (before review: it still counts 640 items). |
| `reviews/` | The review sheets: `review_reviewer_a.csv` (final, imported), `review_reviewer_a_independent.csv` (A's own decisions, before settling), `review_reviewer_b.csv` (the 120-item overlap). They keep only the review columns (`id`, `direction`, `decision`, corrections, `reviewer`, `comment`); `review-export` regenerates the text columns. |

## Sources

| doc_id | Split | English | Thai |
|---|---|---|---|
| `life-act` | test | [Life Insurance Act, OIC unofficial translation](https://oiceservice.oic.or.th/document/File/Law/366/27a49546-cecc-447c-b9d1-f2df6e6793b1.%203%202558).pdf) (consolidated to Amendment No. 3, B.E. 2558) | [OIC compilation of the Act](https://oiceservice.oic.or.th/document/File/Law/457/a4366279-0d54-4a2c-9cf4-b1086a1fa26f.pdf) (ฉบับประมวล, 11 July 2566) |
| `life-act-amendment-4` | memory | [Life Insurance Act (No. 4) B.E. 2562, OIC translation](https://oiceservice.oic.or.th/document/File/Law/367/3493b0b4-d401-4a5e-8308-a84c6a065752.4%20B.E.%202562.pdf) | same compilation, only the sections No. 4 inserted or replaced |
| `non-life-act-amendment-4` | memory | [Non-Life Insurance Act (No. 4) B.E. 2562, OIC translation](https://oiceservice.oic.or.th/document/File/Law/365/da1a5bba-db5c-48b1-b332-9f9338b6d13a.4%20B.E.%202562.pdf) | [OIC compilation of the Non-Life Act](https://oiceservice.oic.or.th/document/File/Law/516/98c1ce9a-dd17-4c26-9ac3-1833e349792d.pdf) (4 September 2566), same sections |

All files were retrieved on 2026-11-07. Their checksums are in `sources.json`.

**Licence.** Thai Copyright Act B.E. 2537, section 7: legislation (7(2)) and
translations made by a government unit (7(5)) are not copyright works. The
Thai texts are the Acts; the English texts are OIC's own translations. The
English Act is marked "Unofficial Translation", pending review by the Office
of the Council of State or OIC. The Thai text governs. No client or
confidential data is involved.

## How it was built

v0.2 is the v0.1 build with the review applied. It is not rebuilt: `dataset
build` would discard the review decisions (and refuses to without `--force`).

```bash
uv run parlance dataset download data/public/v0.1/sources.json   # → data/raw/oic/ (git-ignored)
uv run parlance dataset build data/public/v0.1/sources.json      # the v0.1 files
cp data/public/v0.1/* data/public/v0.2/                          # then set version 0.2 in sources.json
uv run parlance dataset review-import data/public/v0.2/test_set.jsonl   data/public/v0.2/reviews/review_reviewer_a.csv                 # the review (see below)
```

Steps 1–7 below describe the v0.1 build.

1. **Extraction (PyMuPDF).** Only black body text is used. Footnotes (smaller
   type), superscript footnote markers and the blue links to subordinate
   legislation that the Thai compilations insert between sections are
   dropped. Each Act stops at its fee schedule.
2. **Alignment by section number** (`Section 27/2` ↔ `มาตรา ๒๗/๒`), then by
   item (`(1)` ↔ `(๑)`) where both versions number the same items. See
   [ADR 0007](../../../docs/adr/0007-public-test-set-from-oic-insurance-law.md).
   Repealed placeholders ("(ยกเลิก)") are skipped.
3. **Version mismatch.** The Thai compilation includes Amendment No. 4
   (B.E. 2562); the English translation predates it. The sections No. 4
   changed are excluded from `life-act` by rule (`exclude_units` in
   `sources.json`, taken from the compilation's footnotes and checked against
   the English amending Act). Sections No. 4 added (5/1, 73/1, …) exist only in
   Thai and are not aligned.
4. **Checks.** Pairs with extraction defects (detached Thai vowels, Private
   Use Area glyphs) or an implausible length ratio are dropped and listed in
   `build_report.json`: 3 in `life-act`, 1 in the memory documents.
5. **Items.** Each kept `life-act` pair becomes one en→th item (reference:
   official Thai) and one th→en item (reference: OIC English). `context_before`
   is the end of the previous segment of the same document (up to 400
   characters). Registers: `formal_written` (Thai), `formal` (English).
6. **Expected terms** are labelled only when the glossary source term occurs in
   the source *and* its target term occurs in the reference (exact match).
   388 of 640 items had at least one in v0.1; 374 of 622 in v0.2.
7. **Translation memory** is built from the two memory documents only. Rows
   whose normalized text occurs in any test source or reference would be
   dropped (the eval leakage rule); none did.

## Size and what it can show

311 items per direction, above the ≥ 200 per direction targeted for the paired
significance tests (ADR 0006). Median source length is about 200 characters
(English) and 150 (Thai); the longest sections are over 1,500 characters.

Limits to keep in mind when reading results:

- **One register and one document.** Statute text only, so results say
  nothing about customer letters or the `polite_spoken_*` registers. Items
  from one Act are not independent; intervals are optimistic.
- **Sister-document memory.** The memory documents amend the same Acts. The
  sections they mirror most closely (Life 69, 72, 80–82) are excluded from
  the test set, but their wording (licence conditions, Registrar powers,
  penalties) recurs across the Act. With the eval's default retrieval
  (`PARLANCE_MEMORY_LIMIT=3`, `PARLANCE_MEMORY_MIN_SCORE=0.5`, hashing
  embedder, leakage guard on), **59.7% of en→th items (191/320) and 24.7% of
  th→en items (79/320)** in v0.1 get at least one memory example; measured offline
  with `TranslationPipeline.prepare`, no model calls. Expect memory effects
  mainly in en→th.
- **English is an unofficial translation.** It is OIC's own translation, but
  some sentences are literal or awkward. The review fixed English references
  only where they were wrong, not where they were merely awkward.
- **LLM review.** The review checks the references and labels against the
  guideline, but an LLM can miss what a native insurance translator would
  catch, and two ChatGPT sessions share blind spots, so their agreement
  overstates how independent the review is.
- **Layout spaces.** The Thai Non-Life compilation has some extra spaces from
  justified layout. chrF ignores whitespace, but reviewers may fix them.

## Review

Reviewers follow [the review guideline](../../../docs/dataset-review-guideline.md).
Reviewer A reviewed all 640 items; reviewer B reviewed a seeded sample of 120
for agreement:

```bash
uv run parlance dataset review-export data/public/v0.1/test_set.jsonl   --glossary-csv data/public/v0.1/glossary.csv --sample 120 --seed 29 --out review_reviewer_b.csv
uv run parlance dataset review-agreement data/public/v0.2/reviews/review_reviewer_a_independent.csv   data/public/v0.2/reviews/review_reviewer_b.csv
```

| Review | Result |
|---|---|
| Reviewers | `chatgpt-a`, `chatgpt-b` (ChatGPT, same model; LLM, not native speakers) |
| Items reviewed | 640 of 640 |
| Accepted | 593 |
| Fixed | 29 (25 corrected references, 7 corrected expected terms; 3 both) |
| Rejected | 18 (removed): 16 with a chapter heading stuck on the end of a section (an extraction defect), 2 where the English says "life" and the Thai says "non-life" (s127 (3)) |
| Items in v0.2 | 622 (311 per direction) |
| Reviewer agreement | 120 items (seed 29, 60 per direction, 76 distinct sections), **97.5%, Cohen's κ 0.76** |

**Two rounds.** The first round reached κ 0.10. Sheets did not show
`context_before`, so reviewer A rejected 306 numbered list items as
fragments while B accepted them. The export and guideline now show and use
the context. Round 2 re-reviewed those 306 items (A) and the whole overlap
(B). Agreement is measured on the two reviewers' independent round-2
decisions.

**Settling.** The 4 overlap items where A and B differed were settled in
favour of A by the dataset owner (noted in each row's `comment`). Then 7 of
A's term corrections were undone: they added `pub-006` (life insurance
broker) where the English source says only "agent or broker", which the
glossary matcher cannot find in the source. Those items are accepted with
their original labels.

## Baseline

The baseline on this version (google, plain, glossary, full; same settings as
the v0.1 run) is in the [main README](../../../README.md#results), with its
manifest in `docs/results/2026-11-07-baseline-oic-v0.2/`. It took about 64
minutes and cost about USD 7.99 (USD 4.72 for `claude-sonnet-5-5`, USD 3.28
for Google Translate). The v0.1 baseline (review pending) is in
`docs/results/2026-11-07-baseline-oic-v0.1/`.

## Versioning

The directory name is the dataset version. Eval manifests record
`dataset_version` (`oic-insurance-acts@0.2`, read from `sources.json`) and the
test set's sha256 (`0eb34ffc7264591b0c5379620c888bda0c2edd2f18047819e423511b1bb0b849`
for v0.2). Imported review decisions change the file and so its
sha256. A release that changes sources, alignment, glossary or review gets a new
directory. v0.1 is frozen (`tests/unit/test_public_dataset.py` pins its
sha256), so v0.1 results stay reproducible.
