# Document-level context on the public test sets (PAR-177)

**Question.** The document-context features are:

- `summary`: a brief of the document;
- `defined_terms`: one rendering for each term the document defines;
- `window`: neighbouring source text and the model's own previous translations.

Which of them improve translation, by how much, and at what cost? The target was set
before the run, in [`docs/results.md`](../../results.md#document-level-context-summary-defined-terms-neighbouring-segments)
(commit `70a95f9`).

## Setup

- **Model:** `anthropic/claude-sonnet-5-5`, temperature 0, concurrency 8.
- **Data:** the full test sets with their glossaries and translation memories.
  - `oic-insurance-acts@0.2`, en↔th: 311 items per direction, one document (`life-act`).
  - `jlt-insurance-acts@0.1`, en↔ja: 334 items per direction, one document (`insurance-act`).
- **Variants:**
  - `full` (`translate.v1`);
  - `full+stable_prefix` (`translate.v2`, no new section): the baseline;
  - `full` + each of `summary`, `defined_terms` and `window` on its own;
  - `full` + all three.
- **Comparisons:** paired on items, with a bootstrap interval and approximate
  randomization, Holm-corrected (PAR-168).
- **Window:** window size 2, chosen by the sweep below. Window items run in order,
  one chain per direction. The previous targets are the model's own outputs.
- **Cost of the summary and defined-term calls:** charged to the first item of each
  variant and direction. It was $0.01–0.02 per document.
- **Total cost of all runs:** $41.70, including the sweep, the smoke check and the
  cache runs, plus $12.10 for the `document` confirmation.
- **Left out:** vi-v0.1 and th-fleurs-v0.1. They are unrelated sentences with no
  document order, and the eval refuses `window` on them.

**Caveats.**

- The v0.2 references are LLM-reviewed, not native-reviewed. The ja-v0.1 references are
  unreviewed.
- Each test set is one document per direction, so the consistency figures cover one
  document each.
- Outputs are not fully deterministic at temperature 0. The same `full` run on v0.2
  en→th scored 77.1 to 78.6 chrF across the four runs that included it. Only the
  paired comparisons within one run are evidence. Single-run differences under about
  1 chrF are within this noise.

Reproduce. Add `--glossary-csv data/public/<set>/glossary.csv --memory-file
data/public/<set>/translation_memory.csv --concurrency 8` and `PARLANCE_WINDOW_SIZE=2`:

```bash
F=domain,glossary,register,context,memory
uv run parlance eval --set data/public/v0.2/test_set.jsonl --modes full \
  --features $F,stable_prefix --features $F,summary --features $F,defined_terms \
  --features $F,window --features $F,summary,defined_terms,window \
  --compare "llm[domain+glossary+register+context+memory+stable_prefix]:full" \
  --compare "llm[domain+glossary+register+context+memory+summary]:llm[domain+glossary+register+context+memory+stable_prefix]"  # and so on
```

## Results

### Window size (v0.2 en→th, `full+window` against `full` in the same run)

| Window size | chrF `full` | chrF `+window` | Cost / 1k items |
|---|---|---|---|
| 1 | 78.6 | 78.7 | $4.61 |
| 2 | 78.4 | 79.0 | $5.05 |
| 4 | 78.4 | 79.0 | $5.52 |

Size 2 was as good as size 4 and cheaper, so the main runs use 2 (`sweep-w*/`).

### `translate.v2` against `translate.v1` (`full+stable_prefix` against `full`)

| Pair | Δ chrF | p |
|---|---|---|
| en→th | +1.5 [−0.1, +4.2] | 0.260 |
| th→en | −0.1 [−0.5, +0.2] | 0.570 |
| en→ja | +0.8 [−0.4, +2.0] | 0.203 |
| ja→en | +0.1 [−0.3, +0.5] | 0.551 |

The difference is not significant in any direction, and the cost is the same. Moving
the stable part first neither helps nor hurts.

### Each feature against `full+stable_prefix` (Δ chrF, 95% interval, * = significant after Holm)

| Feature | en→th | th→en | en→ja | ja→en |
|---|---|---|---|---|
| `summary` | +0.6* | +0.8* | **+2.6*** | +0.4 |
| `defined_terms` | −0.4 | +0.6* | **+2.3*** | −0.7 (p 0.06) |
| `window` | +0.6* | +0.2 | **+5.0*** | **+1.2*** |
| all three | −0.6 | **+1.2*** | **+4.9*** | +0.5 |

Term accuracy is 99–100% in every cell; no change is significant.

### Cost per 1k items, as a multiple of `full+stable_prefix`

| Feature | en→th | th→en | en→ja | ja→en |
|---|---|---|---|---|
| `summary` | 1.11× | 1.23× | 1.22× | 1.34× |
| `defined_terms` | 1.18× | 1.16× | 1.19× | 1.29× |
| `window` | 1.26× | 1.48× | 1.25× | 1.38× |
| all three | 1.52× | 1.89× | 1.61× | 2.01× |
| all three, prompt cache on | 1.23× | 1.44× | 1.27× | 1.34× |

### Term consistency (share of repeated terms rendered one way)

| Variant | en→th | th→en | en→ja | ja→en |
|---|---|---|---|---|
| `full` | 86% | 93% | 83% | 70% |
| `full+stable_prefix` | 93% | 96% | 83% | 70% |
| `summary` | 93% | 89% | 83% | 65% |
| `defined_terms` | 93% | 96% | 83% | 70% |
| `window` | 93% | 93% | 78% | 65% |
| all three | 93% | 89% | 74% | 70% |

The test sets have 23–28 repeated terms per direction. The share is already high and
moves by one or two terms between variants. No variant raises it by 10 points.

### Prompt caching (PAR-175): all three features, cache off (main run) against cache on (cache run)

| Pair | Cached input | Cost / 1k items, off | Cost / 1k items, on | Change | chrF off / on |
|---|---|---|---|---|---|
| en→th | 33% | $6.16 | $4.97 | −19% | 78.0 / 78.7 |
| th→en | 32% | $4.76 | $3.64 | −24% | 69.3 / 69.3 |
| en→ja | 37% | $4.01 | $3.15 | −21% | 83.5 / 83.8 |
| ja→en | 47% | $3.22 | $2.14 | −34% | 70.2 / 70.2 |

The off and on figures come from separate runs, so chrF differs only by run-to-run noise.
The prompt cache does not change what the model sees.

### Confirmation: the `document` mode (`confirm-*/`)

`document` (`full` + `summary` + `window`) was run against `full+stable_prefix` and
`full` in the same run, with `PARLANCE_PROMPT_CACHE=true`. The two runs cost $12.10.

| Pair | Δ chrF vs `full+stable_prefix` | Δ chrF vs `full` | Cost / segment vs `full+stable_prefix` | Cached input |
|---|---|---|---|---|
| en→th | +0.7 [+0.0, +1.3]* | +0.7 [+0.1, +1.3]* | 1.38× | 0% |
| th→en | +1.4 [+0.9, +1.9]* | +1.2 [+0.7, +1.7]* | 1.70× | 0% |
| en→ja | +6.1 [+4.6, +7.5]* | +5.4 [+4.1, +6.6]* | 1.39× | 0% |
| ja→en | +1.3 [+0.8, +1.9]* | +1.4 [+0.9, +1.9]* | 1.71× | 0% |

- All four directions improve significantly, and term accuracy is 100%.
- The cost goes over the 1.5× limit into English.
- The prompt cache read nothing. Without the defined terms, the stable prefix is under
  the 512-token minimum.
- Term consistency is unchanged: 93% (v0.2); 78% and 65% (ja-v0.1).

ADR 0013 keeps `document` as the default for document translation anyway, and records
the cost overrun.

## Against the target

- **`translate.v2` as the base: go.** No significant chrF drop in any direction.
- **`summary`: go.**
  - Significant +2.6 on en→ja, and significant gains on both v0.2 directions.
  - No significant drop anywhere.
  - Cost 1.11–1.34×.
- **`window`: go.**
  - Significant +5.0 on en→ja and +1.2 on ja→en.
  - No significant drop anywhere.
  - Cost 1.25–1.48×.
  - In document translation it also translates the blocks one at a time.
- **`defined_terms`: go on the letter of the target, with a caveat.**
  - Significant +2.3 on en→ja.
  - Cost 1.16–1.29×.
  - ja→en is −0.7 [−1.2, −0.1]. This is not significant after Holm (p 0.06), but it
    is close, and extra-text outputs rise from 4 to 12 there.
- **All three together: no-go on cost without caching (1.52–2.01×).** With the prompt
  cache on, it costs 1.23–1.44×, inside the limit.
  - Its gains are significant on th→en and en→ja.
  - It does not beat `window` alone on en→ja (+4.9 against +5.0).
  - It is −0.6 (not significant) on en→th.
- **Consistency route:** not met by any variant (see above).
- **Prompt caching: go.** Cost per 1k items falls 19–34% with all three features on.
  Cache reads cover 32–47% of input. Quality is unchanged.

Japanese gains far more than Thai. A likely reason: the ja-v0.1 items are short
paragraph-level segments of one statute, with many in-line definitions
(「X」という), so neighbouring text and the summary say more about each one. Whether a
feature joins `full` is decided in
[ADR 0013](../../adr/0013-document-mode-for-document-context.md): `full` is unchanged,
and a new `document` mode (`full` + `summary` + `window`) is the default for document
translation.
