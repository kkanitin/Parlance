# Review write-back experiment — 2026-11-08T13:51:46+00:00

- Dataset: `data/public/v0.2/test_set.jsonl` (version `oic-insurance-acts@0.2`, sha256 `0eb34ffc7264`)
- LLM: `anthropic/claude-sonnet-5-5`; mode `full`; prompt `translate.v1@8efe4b52`
- Memory: `data/public/v0.2/translation_memory.csv` + 312 reviewed entries (write-back condition only); limit 3, min score 0.5; leakage guard on
- Git: `bffc563-dirty`

| Pair | N | chrF without | chrF with write-back | Δ chrF [95% CI] | p (Holm) | TM hit rate without → with | Δ Term acc. (pp) | Cost (USD) |
|---|---|---|---|---|---|---|---|---|
| en->th | 155 | 79.6 | 81.2 | +1.6 [+0.8, +2.4] * | <0.001 | 55% → 73% | +0 [+0, +0] | 1.2105 |
| th->en | 155 | 67.4 | 68.8 | +1.4 [+0.7, +2.2] * | <0.001 | 27% → 45% | +1 [+0, +2] | 0.7855 |

Reviewed part: 312 items written back as reviewed translations; evaluated part: 310 items per condition. Errored calls: 0.

Δ = write-back minus without, on items both conditions translated (paired bootstrap 95% interval; approximate-randomization p, Holm-corrected per pair and metric); * = significant at 0.05. TM hit rate = items whose prompt had at least one memory example.
