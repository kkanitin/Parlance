# Critique and refine on the public test set (PAR-169)

Does a second pass pay off? In that pass an MQM critic (Opus 5.5) annotates the draft's
errors, and the translator (Sonnet 5.5) fixes only the flagged spans. The go/no-go
target was committed to [`docs/results.md`](../../results.md#critique-and-refine-is-a-second-pass-worth-its-cost)
before these runs (commit `4190723`).

> v0.2 references and term labels were reviewed by an LLM, not by a native speaker
> (PAR-21). An LLM critic is scored here against LLM-reviewed references. A critic that
> shares the reviewers' preferences can look better than it is. A critic that fixes
> something the reference also gets wrong can look worse. Read chrF differences
> below about one point as noise in either direction.

## Setup

- **Test set:** `oic-insurance-acts` v0.2, all 622 items (311 en→th, 311 th→en), with
  its glossary and translation memory.
- **Baseline:** `full` on `anthropic/claude-sonnet-5-5` (prompt `translate.v1@8efe4b52`).
- **Refine variant:** the same features plus `refine`
  (`llm[domain+glossary+register+context+memory+refine]`). The critic is
  `anthropic/claude-opus-5-5` with `critique.v1`, and refine uses `refine.v1` on the
  translator. The severity floor is `minor`.
- **Two runs**, each paired on items within itself, both at git `4190723`, concurrency 8,
  with no rate-limit retries:
  - [`scope-all/`](scope-all/summary.md): `PARLANCE_REFINE_SCOPE=all`. Every
    segment goes to the critic. No quality estimate.
  - [`scope-needs-review/`](scope-needs-review/summary.md):
    `PARLANCE_REFINE_SCOPE=needs_review`, `--quality-estimate` with
    `PARLANCE_JUDGE_MODEL=anthropic/claude-haiku-5-5` and
    `PARLANCE_REVIEW_THRESHOLD=0.85` (the PAR-67 recommendation). Only segments the
    needs-review flag picks go to the critic. The threshold is not in the manifest; each
    result's `review.threshold` records it. The judge runs on both variants (twice on
    the refine variant: draft, then refined segments), so both cost columns include it.

Reproduce (add `--glossary-csv data/public/v0.2/glossary.csv --memory-file
data/public/v0.2/translation_memory.csv --concurrency 8` and the environment above):

```bash
uv run parlance eval --set data/public/v0.2/test_set.jsonl --modes full \
  --features domain,glossary,register,context,memory,refine [--quality-estimate]
```

## Results

Δ = refine variant minus `full`, paired on all 311 items per direction. Intervals are
95% paired bootstrap intervals; p values are approximate randomization with Holm
correction. Cost per segment is the run's cost divided by its segments (524 en→th, 655
th→en).

| Run | Pair | Δ chrF | p | Δ Term acc. | Cost / segment (full → refine) | Δ latency / segment |
|---|---|---|---|---|---|---|
| scope all | en→th | +0.6 [−0.6, +2.5] | 0.93 | +0 pp | $0.0024 → $0.0072 (3.0×) | +1.7 s |
| scope all | th→en | +0.2 [−0.2, +0.5] | 0.38 | −0 pp | $0.0012 → $0.0050 (4.2×) | +1.4 s |
| needs_review | en→th | −0.1 [−0.7, +0.4] | 0.78 | +0 pp | $0.0025 → $0.0037 (1.5×) | +0.5 s |
| needs_review | th→en | +0.2 [−0.1, +0.6] | 0.24 | +0 pp | $0.0013 → $0.0027 (2.03×) | +0.6 s |

In needs_review, `full` includes the judge's cost too, so its ratios are against `full`
with the judge.

Term accuracy is 100% in every row, so there is nothing for refine to gain there.
Total spend was about $15 ($9.02 for scope all, $5.94 for needs_review, $0.02 for a
2-item check).

**What the pass did:**

| Run | Pair | Sent to critic | Annotations (acc / term / flu / style) | Segments changed | Fallbacks |
|---|---|---|---|---|---|
| scope all | en→th | 524 of 524 | 18 / 1 / 11 / 2 | 32 (6%) | 0 |
| scope all | th→en | 655 of 655 | 19 / 2 / 17 / 16 | 48 (7%) | 0 |
| needs_review | en→th | 65 of 524 | 12 / 2 / 5 / 0 | 17 (3%) | 1 |
| needs_review | th→en | 132 of 655 | 23 / 1 / 12 / 1 | 29 (4%) | 0 |

In needs_review, segments needing review fell from 68 to 59 (en→th) and from 132 to 116
(th→en). The one fallback was a draft that lost its segment numbering, so it was not
refined. Every item without a change kept its draft byte for byte (543 of 543 in scope
all).

## Reading the refined segments

The critic flags few segments: Sonnet's `full` drafts are already close to the
references (chrF 78 / 68). It changes 3–7% of segments, so a gain on those items is
diluted roughly fifteen-fold in corpus chrF. On the refined items themselves, sentence
chrF against the reference rose on 35, fell on 12 and stayed within ±0.5 on 32 (scope
all; mean +3.0). In needs_review it rose on 14, fell on 7 and was unchanged on 25.

Fixes that read as real corrections:

- Removed content the source does not have: หรือเทียบเท่า ("or equivalent"), which
  broadened a legal qualification, and an added "by the liquidator".
- Statute register in English: "will be penalized with" became "shall be liable to".
- Thai legal wording: ค่าคอมมิชชั่น (loanword, misspelt) became ค่านายหน้า, a redundant
  กรมธรรม์ของกรมธรรม์ was removed, and a spurious space in ในเรื่อง ดังต่อไปนี้ was dropped.

Changes that made things worse, or only look worse:

- **Segment boundaries.** The critic sees each segment on its own. It flagged "of the
  following" as added (the list is in the next segment) and had it removed. It also
  moved ให้ยกเลิก to the front of a fragment that starts mid-sentence, where the draft
  had followed the split source.
- **Right flag, wrong fix.** It flagged "has been revoked, by the liquidator" correctly
  as misattributing the act, but the refiner wrote "of the liquidator", which is no better.
- **Correct by the source, worse by the reference.** Restoring "(ค.ศ. 1956)" or
  "prescribed by notification of the Commission" follows the source but lowers chrF
  against references that leave them out. This is the reference risk noted at the top.

## Verdict

**No-go against the pre-registered target.** Neither scope gives Δ chrF ≥ +1.0 with
significance in either direction. Nothing gets significantly worse. On cost,
`needs_review` is within the 2× bar for defaults en→th (1.5×) and just over it th→en
(2.03×), measured against `full` with the same judge. Against plain `full` from the
scope-all run it is about 1.6× and 2.3×. With no measured gain, it does not earn a
default either way. `refine` stays in the code, off by default, as an opt-in
feature documented with these numbers. ADR 0012 records the decision.
