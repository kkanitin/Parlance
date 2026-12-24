# Evaluating translations

How Parlance measures whether context helps: the eval command, translation memory hit
rates, the ablation study, significance testing, local models, and the public test
sets with their sizes and run times. The measured numbers are in [Results](results.md).

- [Modes and translation memory retrieval](#modes-and-translation-memory-retrieval)
- [Measuring translation memory](#measuring-translation-memory)
- [Ablation study](#ablation-study)
- [Is a difference real?](#is-a-difference-real)
- [Run with a local model](#run-with-a-local-model)
- [Public test set](#public-test-set)
  - [Test set sizes](#test-set-sizes)
  - [Faster runs](#faster-runs)

## Modes and translation memory retrieval

- **Modes** turn context features on one at a time: `plain` → `glossary` → `full`,
  with `google` and `deepl` as external baselines (see
  [usage](usage.md#machine-translation-baselines)). Terms are checked in **every** mode,
  so the modes can be compared directly. For ablation there are leave-one-out
  modes (`full-minus-domain`, `-glossary`, `-register`, `-context`, `-memory`)
  and custom feature sets (`--features glossary,memory`, labelled
  `llm[glossary+memory]`); see [Ablation study](#ablation-study).
- **Translation memory** (`full` mode) retrieves approved translations of
  similar segments: pgvector cosine search finds candidates, then a rapidfuzz
  ratio on profile-normalized text re-ranks them. Final score = 0.5 × cosine +
  0.5 × fuzzy; matches below `PARLANCE_MEMORY_MIN_SCORE` (0.5) are dropped and
  at most `PARLANCE_MEMORY_LIMIT` (3) go into the prompt. The embedder is
  `PARLANCE_EMBEDDER`: `hashing` (default, torch-free character trigrams,
  effectively a fuzzy matcher) or `bge-m3` (semantic, `--extra embed`).

## Measuring translation memory

`uv run parlance eval --set … --modes glossary,full` reports, per pair and mode,
the **TM hit rate** (items whose prompt had at least one memory example) next
to chrF and terminology accuracy, plus a **Difference vs `glossary`** table.
`results.jsonl` records the examples, their count and scores per item. The
manifest records the memory source, embedder, limit, minimum score, a snapshot
(row count + sha256 of row content hashes) and the leakage rule.

Leakage guard: a test item can never retrieve itself. Memory entries whose
normalized source text occurs in the item's source, or whose normalized target
text occurs in the item's reference, are skipped before the limit applies.
This holds for every entry, whatever its origin (imported or reviewed).

## Ablation study

`full` switches on five context features at once, so `full` vs `glossary` says
*that* context helps, not *which* feature. An ablation run answers that:

```bash
uv run parlance eval --set tests/fixtures/smoke.jsonl --ablation \
  --glossary-csv data/glossary.csv --memory-file data/translation_memory.csv
```

`--ablation` expands to `glossary`, `full` and one `full-minus-<feature>` mode
per feature in `full` (seven modes). Before starting, it prints the list and the
estimated number of model calls: one per item per mode, so items × 7 (retries
are not counted). It replaces `--modes`. Add `--features a,b` (repeatable) to
include custom feature sets as well.

`summary.md` then has a **Feature contribution** table per language pair. Each
row is `full` minus `full-minus-<feature>`, which is that feature's marginal
contribution *given all the others*:

- **Δ chrF / Δ Term acc. (pp)**: positive means the feature helps.
- **Δ Forbidden**: negative means the feature prevents banned variants.
- **Δ Cost / Δ Avg latency**: what the feature adds (longer prompts cost more).
- **Errors (full / without)**: errored items are excluded from both sides.
  Δ chrF and Δ Term acc. are computed on the items both modes translated (see
  [Is a difference real?](#is-a-difference-real)). The other deltas come from
  the main table, so if the counts differ, those deltas cover different items.

Leave-one-out deltas do not add up to `full` minus `plain`: features overlap
(e.g. memory examples already use approved terminology, so removing the glossary
may cost little while memory is on). On the synthetic smoke set the deltas only
show that the pipeline works; small differences on 10 items are noise. If a run
has only some of the modes, the table shows the features it can and a note
names the modes to add. The manifest's `feature_sets` records the exact flags of
every mode and feature set in the run.

## Is a difference real?

On a few dozen items, a +1 chrF gain can be noise. Every Δ chrF and Δ Term acc.
cell in the **Difference vs `glossary`** and **Feature contribution** tables
therefore reads like `+1.8 [+0.4, +3.1] *`:

- The **difference** and its **95% confidence interval** come from a paired
  bootstrap over items. Only items that both modes translated successfully are
  used (**Paired N**). Corpus chrF is recomputed for every resample; it is never
  an average of sentence scores.
- **p chrF / p Term** are two-sided p-values from a paired approximate
  randomization test (the test behind sacrebleu's `--paired-ar`).
- **`*`** marks p < 0.05 after Holm correction within each table, language pair
  and metric. Without correction, an ablation run's five comparisons per metric
  would give a false positive about a fifth of the time.
- A **Small sample** note appears when any comparison has fewer than 50 paired
  items.

To compare any two variants, add `--compare A:B` (repeatable; A and B are labels,
modes or feature sets of the run, e.g. `full@ollama_chat/qwen3:8b:full`). Each
`refine` variant is compared with the same features without `refine` anyway, each
`naturalize` variant with the same features without `naturalize`, each
`language_pack` variant with the same features without `language_pack` (PAR-221), and each
`genre_conventions`, `genre_rewrite` (PAR-235) or `locale_formatting` (PAR-236) variant with
the same features without that one, when the run has that variant.

Two drafts from the same prompt differ even at temperature 0, so variants that differ only
in a pass after the draft are also compared through that noise. `--share-answers` (PAR-239)
sends each distinct prompt once and gives every variant the same answer, so they start from
one draft. It covers every model call: draft, refine, critic, naturalize, meaning check and
quality estimate. Each variant's cost still counts every answer it used, so the run costs less
than their sum. A shared answer takes no time, so the run's latency and times show as "–"
everywhere, `experiments record` included. The manifest records it as `share_answers`.

It does **not** hold with `window`: that prompt contains the variant's own earlier outputs, so
once a later pass changes one, the rest of that document gets its own drafts. The eval warns
when a `window` variant has such a pass.

A `naturalize` result also keeps `unchecked`, the text as it would be without the
meaning check, to measure that check without a second run.

The
**Comparisons** table shows Δ chrF and Δ Term acc. as above, with Holm correction
within that table. It also shows Δ cost and Δ model latency **per segment**: each
variant's cost and latency over its successful items, divided by their segments.
Runs with `refine` also get a **Refine pass** table: segments sent to the critic,
annotations by MQM category and severity, segments changed, fallbacks, and segments
needing review before and after refine. Runs with `naturalize` (PAR-220) get a
**Naturalize pass** table per variant and direction: segments sent to the rewrite,
rewritten, accepted and rejected by the guard, the acceptance rate (accepted / rewritten,
"–" when nothing was rewritten), the rejection reasons summed over items (e.g.
`facts 3, terms 1`, most frequent first: a gate name, `length`, `terms`, `forbidden`, `guard_error`, `document:<gate>` / `document:terms` when the kept rewrites together made the whole text worse, `meaning:added` / `meaning:dropped` / `meaning:changed` when the meaning check (PAR-237) found the rewrite says something the source does not and the draft did not, `meaning:neighbour` for a rewrite next to such a one, or `meaning_check_error`), the rewrite calls' cost ("unknown" when
only some calls had a price), and the rewrites the meaning check judged with its calls' cost. The counts are stored as `naturalize_counts` in the manifest.

`comparisons.json` in the run directory has every comparison: pair, mode,
baseline, metric, paired N, difference, interval, and raw and adjusted p-values.
Resampling is deterministic. `--seed` (fixed default), `--bootstrap-resamples`
(1000) and `--permutation-trials` (10,000) are recorded in the manifest under
`significance`. See [ADR 0006](adr/0006-paired-significance-for-eval.md).

## Scorecards and experiments (quality tuning)

Quality tuning (PAR-198) compares runs on the translation scorecard
([ADR 0014](adr/0014-translation-scoring-method.md)), not on chrF alone. A run is scored
after it finishes, so an old run can be scored again and a paid critic call can be retried
without translating again:

```bash
uv run parlance eval-score runs/<id>                 # L1-L4 + overall per item (critic x3: paid)
uv run parlance eval-score runs/<id> --no-critic     # no model call: no L4 MQM
uv run parlance experiments record runs/<id>         # configuration + scores into Postgres
uv run parlance experiments list
uv run parlance experiments show <run-a> <run-b>:full   # side by side, changed fields marked
```

`eval-score` runs the existing scorer, unchanged, on every (item, variant) output: L1
gates, L2 terminology against the glossary the run used, L3 metric against the reference
(COMET with the `comet` extra, else chrF), L4 MQM (critique.v2), and the overall score with
the configured weights. It writes two files into the run folder, holding scores only and
no text:

- `scorecards.jsonl`: one row per item.
- `scorecard.json`: the scoring configuration (scoring method version, weights, critic
  model, template, judge repeats) and one summary per variant and direction.

**Scoring method version.** `scoring_method_version` names the scorer's method
(`SCORING_METHOD_VERSION` in `src/parlance/eval/scorecard.py`). Bump it, with a line in
the history there, whenever a change to the scorer changes a layer score or overall for the
same translations. A scorecard.json without the field reads as version 1.

- **1**: scored before the field existed, so before PAR-224 and PAR-225.
- **2**: the L1 facts gate reads an era after the year and a CE gloss as one date
  (PAR-224); L2 scores the item's labelled expected terms (PAR-225).
- **3**: L2 finds a segment's labels against the whole glossary, so a label inside a longer
  glossary term is not expected there, and leaves out (with a warning) a label found in no
  segment; the L1 facts gate reads an all-caps "BE" before a word as the verb, not an era.

`eval-compare` warns and `eval-gate` refuses across versions, as for any other scoring
setting below.

Each summary has:

- **L1**: items with a failed gate, and failures per gate.
- **L2**: mean glossary adherence over items with a labelled term, and consistency (from
  the eval manifest: repeated terms rendered one way).
- **L3, MQM and overall**: means over the items where each layer ran.
- **MQM error rates**: major and minor errors per 500 English-side words. The English side
  is the source of en→th and the reference of th→en, so every run has the same
  denominator.

The two directions are always reported apart, never averaged.

**Locale.** An item with no target locale of its own gets the target language's default,
en-GB for English. When a test set's references follow another convention, run
`eval --target-locale en-US`. The OIC references and glossary v2 spell "license" the US
way, and PAR-208 found the critic marking every "license" as a British-English locale
error. The translator, the gates and the critic all see the locale. It is recorded in the
manifest as `target_locale_overrides`, and `eval-score` applies it again. Only targets
change: telling Sonnet that the English source of en→th was en-US made it write Arabic
digits in the Thai. The test set's own locales always win.

**The LLM judge is run several times.** L4 comes from an LLM critic, and its score varies
between calls. `eval-score` therefore calls the critic `--judge-repeats` times per item
(default 3; each repeat is a paid call). The item's MQM score, overall score, error
counts and translationese count are the **means** over the repeats. The row also records
their spread (low, high, standard deviation), and each summary gives the mean standard
deviation (`mqm_repeat_stdev`). The gates, terms and metric don't vary, so they are
computed once. Each repeat's overall score is the scorer's own; averaging the repeats is
the only rule added on top. Overall is averaged over the repeats where the critic ran: a
repeat without MQM reweights overall to terminology and metric alone, so the two never
mix. The repeat count goes into `scorecard.json` and the experiment record. (ADR 0014's
one critic call per request still holds for `POST /score`.)

**Failed scoring.** A repeat whose scoring fails (a rate limit past its retries, or any
other error) is left out of its item's mean and counted in `failed_repeats`. An item none
of whose repeats was scored is written unscored, with the error's type as its reason
(never its message, which can quote the text). `eval-score` still writes the rest of the
run, records the counts in `scorecard.json` (`scoring_failures`) and warns; it writes
nothing only when every item failed. The critic calls already paid for are never lost.

**Labels.** L2 counts each item's labelled `expected_terms`, the terms eval's term
accuracy is scored on, not every glossary term the scorer would match in the source
(PAR-225). An item with no label has no L2 score. The two still differ in one case: the
scorer credits a target span inside a longer glossary term to the shorter term when the
source has only the shorter one (ใบอนุญาตเป็นตัวแทนประกันชีวิต for "a life insurance
agent" with no "life insurance agent license"); term accuracy does not. Runs scored before
PAR-225 matched the glossary instead and read as scoring method version 1; re-score them
with `eval-score --no-critic` on a copy of the run folder to compare L2 (it overwrites the
scorecard files, MQM included).

**Glossary.** `eval-score` scores L2 against the glossary the run used. It hashes the
terms it loads for the run's items, as eval did, and refuses (exit 2) when the hash is not
the manifest's `glossary_sha256`; pass the run's glossary with `--glossary-csv`.
`scorecard.json` records the hash it scored against.

**Comparing two runs.** Use `eval-compare` when two runs differ in one thing (prompt,
glossary, model):

```bash
uv run parlance eval-compare runs/<baseline> runs/<changed> --variant full --out compare.json
```

It pairs the two scored runs item by item (B minus A) and refuses runs that used
different test sets (sha256) or different items. It warns, naming each setting, when the
runs were scored differently (scoring method version, weights, MQM severity or terminology
weights, critical cap, critic model or template, target locales, COMET): their MQM and
overall scores do not compare, and across scoring method versions no layer does. For each direction and each scorecard
layer it reports the difference on the items both runs scored, with a paired bootstrap
interval and a randomization p-value. These are the seeded statistics from the section
above, with `--seed`, `--bootstrap-resamples` and `--permutation-trials`. The layers are:

- L1 failure rate
- adherence
- metric
- MQM
- major and minor errors per 500 English-side words
- overall

Consistency is measured per document, so it gets a difference but no test. A difference
on a 0-100 metric below `--noise` (default 3 points) is marked **noise**. With ~50 items
per direction one item is ~2 points, so count it as a gain only if it repeats. Directions
are reported apart, never averaged. Then it compares the runs' speed and cost, with a
latency or cost rise over 25% called out (see [Speed and cost](#speed-and-cost)). The
command makes no model calls.

`experiments record` stores each variant of a scored run as one experiment in Postgres
(`experiment`, `experiment_score`, `experiment_speed`, `experiment_naturalness`, migrations
0006 to 0011; 0010 adds the naturalize stage time, 0011 makes room for longer variant
labels). It stores configuration, scores,
[speed](#speed-and-cost) and [naturalness](#naturalness) only:

- run id: the name eval gave the run's folder (`run_id` in the manifest; a run made before
  it is named by its start time), so a committed run renamed `run-1` keeps its own id
- dataset version and sha256, subset, target locale overrides
- prompt template (the one each variant ran on: `variant_prompt_templates` in the
  manifest; it names the genre section when at least one item was shown it), model (a Google or DeepL variant's own, never the LLM's), temperature,
  features
- translation memory limit, minimum score, embedder and snapshot hash
- glossary source and content hash (`glossary_sha256` in the manifest)
- critic model, judge repeats, weights, git sha
- concurrency and the client machine (`measured_on`), the conditions speed was measured
  under
- per direction: the scorecard summary, with the critic's cost as `judge_cost_usd` (it
  was named `cost_usd` before migration 0008), and the run's speed and translation cost
  from `speed.json` (rebuilt from `results.jsonl` when the run has none; neither: no
  speed rows)
- per direction and comparison: the run's naturalness against another run or the
  reference, from its `naturalness/` reports (none: no naturalness rows)

An eval never needs the database; recording is a separate step. `experiments show A B`
takes `RUN` or `RUN:variant` (a run with several variants needs the variant). It marks
the configuration fields that differ and lists each direction's results and speed. It
warns when the two runs used different test sets or different weights, since their results
do not compare, and when they were measured at another concurrency or on another machine,
since their speed does not.

**Regression gate.** No change ships that brings back a critical error or lowers quality
beyond noise compared with the last accepted version (PAR-211):

```bash
uv run parlance eval-accept runs/<id> --variant full   # explicit; writes docs/results/accepted-runs.json
uv run parlance eval-gate runs/<new> --variant full    # 0 pass, 1 fail, 2 refused
```

The accepted-runs file is committed. It has one entry per test set (dataset sha256),
holding the accepted run's per-item scores (ids and numbers, no text), so the gate works
without the git-ignored `runs/` folder.

The gate **fails** when either of these holds:

- An item has an L1 gate failure the accepted run did not have, or the accepted run
  scored an item this run could not.
- The overall score drops by more than `--noise` (3 points) in either direction.

It **refuses** (exit 2) when there is no accepted run for the test set, the items differ,
or the run was scored differently from the accepted run: another scoring method version,
other weights, MQM severity or terminology weights, critical cap, critic model or template
(`--no-critic` included), target locales or COMET settings. An accepted entry without a
scoring method version reads as version 1. The refusal names each setting that differs. The
number of judge repeats may differ. The output names the failing items and gates by id.

Run the gate after every eval that tests a change to prompts, context, glossary or model.
Accept a new run only after reviewing it with `eval-compare`. See
[commands](../agent/docs/commands.md#quality-regression-gate-par-211) for where the gate
sits among the local checks.

**Calibrating the judge.** L4 comes from an LLM, so check it against a person before
relying on it (PAR-205). The four commands make no model call:

```bash
uv run parlance judge-calibration sample runs/<id> docs/results/<folder>   # seeded sample + blind sheet
uv run parlance judge-calibration import <sheet.csv> docs/results/<folder> --reviewer <name> --date <YYYY-MM-DD>
uv run parlance judge-calibration report docs/results/<folder>
uv run parlance judge-calibration weights docs/results/<folder> runs/<id> --rescored <copy> --out docs/results/<review>
```

- **`sample`** draws, per direction, `--focus-per-direction` outputs (default 10) of
  `--focus-variant` (default `full`). It adds `--others-per-direction` outputs (default 5)
  of the other variants, to widen the range of quality, never repeating an item.
  - It writes `sample.json` (ids, variants and the judge's stored scores, no text) to
    commit.
  - It writes a blind sheet with the source and translation to the git-ignored run folder.
    The sheet has no variant, reference or judge score.
- **The reviewer** fills `errors` in the judge's own categories and severities
  (`critique.v2`), e.g. `accuracy/major; fluency/minor/translationese` or `none`. They
  fill `accept` with yes (ship it with no edits) or no.
- **`import`** checks that every segment is graded and writes `annotations.jsonl`. It
  holds no text and no comments.
  - Each grade records its reviewer. When someone else graded one direction, name them
    with `--pair-reviewer 'th->en=<name>'` (repeatable), for example a model a
    reviewer delegated to. `report` then names the reviewer of each direction and warns
    that the pooled `all` row mixes them.
- **`report`** compares the two per segment, with no span alignment:
  - Spearman's ρ of MQM, with a bootstrap interval. The reviewer's MQM uses the judge's
    formula and word count.
  - Precision and recall of "has a major or critical error". The judge counts a severity
    when its mean over the repeats reaches 0.5.
  - Cohen's κ, unweighted and quadratic, on the worst severity.
  - The "no edits needed" rate with a Wilson interval, for the focus variant per
    direction.

- **`weights`** (PAR-210) recomputes each sampled segment's overall score under a fixed
  set of layer weightings and compares each with the reviewer's MQM. It reports Spearman's
  ρ, the paired difference from the default with a bootstrap interval, and the AUC of
  accepted against rejected segments. It writes `weights.json`.
  - The score is computed by the scorer's rule, applied to the item's layers. For an
    item with several scoring units it can differ from the stored `overall` by a few
    points.
  - `--rescored` takes L1 and L2 from a copy re-scored with `eval-score --no-critic`.
  - The default changes only if a weighting gains 0.15 or more in ρ in the
    reviewer-graded direction, with an interval above 0.

The first calibration is in
[`results/2026-12-06-judge-calibration-oic-v0.3/`](results/2026-12-06-judge-calibration-oic-v0.3/),
and the weight review in
[`results/2026-12-19-weight-review-oic-v0.3/`](results/2026-12-19-weight-review-oic-v0.3/).

## Naturalness

COMET and chrF don't see translationese, and the MQM critic flags it only as minor
errors, so naturalness has its own measure (PAR-218, epic PAR-217): a pairwise judge.

```bash
uv run parlance eval-naturalness runs/<b> --against-reference --genre "song lyrics"
uv run parlance eval-naturalness runs/<b> --against runs/<a> --genre "song lyrics"
```

For each item, the judge (default: the critic model) sees the source and two target
texts: B is the run judged, and A is another run on the same items (`--against`) or the
dataset reference (`--against-reference`). It answers which text reads more like text
written natively in the target language for `--genre`, or a tie. Separately, it says
whether either text changed the meaning. The source is shown only for that check.

- **Language-neutral.** The prompt (`naturalness.v1.md`) names no language and uses no
  script but Latin. The target language, its locale and the genre come in as
  placeholders, and a unit test checks this.
- **Not trusted for en→th.** Against the project owner's blind picks on 30 pairs, `v1`
  agreed on 58% of decided items and `v2` (`--template-version v2`) on 60%, and both
  over-credit rewrites (PAR-232, [results](results.md#naturalness-the-judge-is-not-trusted-for-enth)).
  Don't report an en→th win rate as a gain without a native check.
- **Order.** Which text is shown first is a coin drawn from `--seed` per item and repeat.
  A judge that favours one position cancels out, and how often the first text won is
  reported as **position bias**.
- **Pattern rate.** Where the target language has a translationese pack (PAR-219; Thai
  only so far), the command also prints how often the pack's regex patterns occur in A and
  in B, per 1,000 English-side words, and writes the counts to
  `naturalness/patterns/`. It is offline and free, and only a rough proxy: native text has
  some hits too (the Thai regexes give about 2.3 per 1,000 on the native Thai side of
  `v0.3`, mostly adverse ถูก passives, which are correct Thai), and patterns no regex can
  see, or that native text uses as much (มีการ), are not counted. It is not stored in the
  experiment record. The table gives the pack's review status: the Thai pack is
  self-reviewed from `th.v3` (by the project owner, not an independent linguist), and runs
  that name `th.v1` or `th.v2` used an unreviewed one.
- **Layout.** `--flatten-lines` puts each text and the source on one line before
  judging. When the two sides are laid out differently (a lyric in lines, a translation
  that comes back as one paragraph), the judge could otherwise win on line breaks alone.
  Run it as a control, and read the flattened result as the one about wording. Texts that
  differ only in layout then tie with no call.
- **One direction.** `--pair en->th` judges only that direction, and names its files with
  the pair (`…__en-th.json`). Use it when the other direction's reference is not native
  text (the English of `oic-insurance-acts` is a translation of the Thai Act), so no call
  is spent on a comparison that says nothing about native text.
- **Repeats.** Each item is judged `--repeats` times (default 3, each a paid call). Its
  score is B's share of the judged repeats: a win counts 1, a tie 0.5, a loss 0.
  Identical texts are a tie with no call.
- **Per direction:**
  - B's **win rate** (0-100), with a bootstrap interval over items and a randomization
    p-value against no preference (50).
  - The **tie share** and position bias.
  - The share of items where A or B changed the meaning: flagged in at least half the
    repeats.
  - The **verdict**: "B reads more native" only when the interval is above 50 and p is
    below alpha (0.05), "A reads more native" only when the interval is below 50 and p is
    below alpha, and otherwise "no difference shown". The p-value rule matters on few
    items: the interval of one item, or of a few that all agree, is a single point, while
    p cannot fall below 0.05 with fewer than 6 judged items.
- **Output.** It writes `naturalness/<B variant>__vs__<A>[__flattened][__<pair>][__<version>].json`
  (the prompt version only if it is not the default, `v1`; settings and summaries) and `.jsonl` (counts per item) to B's run folder. They hold ids and numbers only, never
  the texts or the judge's reasons, since a reason can quote the text. A name too long for
  a file is cut and ends in a hash; the report inside holds both variants in full.
  - `eval-compare A B` prints B's naturalness against A in each layout it has been judged
    in (kept, then flattened), and `--out` lists them under `naturalness`.
  - `experiments record B` stores it in `experiment_naturalness` (migration 0009), and
    `experiments show` lists it with its judge model and prompt, and warns when they
    differ: win rates from two judges do not compare.

Before trusting the judge, check that it prefers native-written text over a translation
of the same content. If it doesn't, it can't see translationese. Where no native text in
the target language exists for a test set (the English side of `oic-insurance-acts` is a
translation of the Thai Act), use native text and a round trip through the pipeline. The first check, and the baseline the rest of
PAR-217 measures against, is in
[`results/2026-12-19-naturalness-baseline-lyrics/`](results/2026-12-19-naturalness-baseline-lyrics/).
The ablation of the rewrite pass and the Thai pack on TH↔EN, with a generality check on
en↔ja and en↔vi (PAR-221), is in
[`results/2026-12-20-naturalness-ablation-oic-v0.3/`](results/2026-12-20-naturalness-ablation-oic-v0.3/).
It also judges each rewrite against its own draft, which removes the draft-to-draft noise
of comparing two variants.

## Speed and cost

Every eval run measures how long it took and what its translations cost, per variant and
direction (PAR-229), so a quality change shows what it costs in speed and money. Eval
writes them to `speed.json` next to `results.jsonl` (numbers only, never text), adds a
**Speed** table and a stage table to `summary.md` and the run page, and records the client
machine in the manifest (`machine`: OS, CPUs, memory, NVIDIA GPU). For a run made before,
rebuild the file offline:

```bash
uv run parlance eval-speed runs/<id>   # writes runs/<id>/speed.json from results.jsonl
```

A run made before PAR-229 has model time, tokens and cost; its item, document and stage
times and its model calls show as "–", never as 0. A run with `--share-answers` has cost and
calls but no times.

What each number means (over an item's successful translation; errored items are left
out):

| Number | Definition |
|---|---|
| Item ms p50 / p95 | An item's wall-clock time end to end: the document context calls it made itself (on any attempt), every pipeline stage and check. Rate-limited attempts and backoff waits are not in it, nor any wait for another item's document context call (it depends on `--concurrency`). p50 and p95 are over items. |
| Segment ms p50 / p95 | An item's time divided by its segments (one call translates all of an item's segments), then p50 and p95 over items. |
| Model ms / segment | `latency_ms` over segments: the draft, critique, refine and naturalize calls only. The only latency older runs have. |
| Document ms | The summed item times of one document (doc id and direction), over documents whose items all translated. Compute time: with `--concurrency` above 1 the items overlap, so the document finishes sooner. |
| Stage ms per segment | Each stage's total over the timed items, divided by their segments. `document_context` = the summary and defined-terms calls, each counted once, on the item that made it (later items find it cached); `retrieve` = segmenting, glossary lookup, memory retrieval and prompt build; `translate` = the draft call; `critique` and `refine` = the refine pass; `naturalize` = the naturalize rewrite call and its meaning check (PAR-237); `quality` = the quality estimate; `check` = the term, fact and output checks and the naturalize guard. The stages add up to slightly less than the item time. |
| Calls / segment | Every model request (draft, critique, refine, naturalize, quality estimate, failed ones included), plus the document context calls on the item charged with their cost, plus every failed document context request (a failed summary is not cached, so each item that needs it asks again). A machine translator's request counts as a call. |
| Tokens and cost per segment, cost per 1,000 segments | The translation's usage, every call above included. The judge's cost belongs to scoring (`eval-score`, `judge_cost_usd`), never to the run. |
| Retries (ms) | Rate-limited attempts and the time spent on them and on backoff waits. |

**Warm-up.** The first items of a run also pay one-off costs, such as loading the Thai
word segmenter or opening a provider connection. They show in p95 and the mean, not in
p50; on a small run, read p50.

**Same conditions.** Latency depends on the machine, the network, the provider's load and
`--concurrency`. Compare runs made at the same concurrency on the same machine; the
manifest records both, and `experiments show` and `eval-compare` flag a difference. For a
local model, the server may be another machine: its endpoint and weights are in the
manifest's `llm_models`, and its cost is the configured rate
(`PARLANCE_LLM_USD_PER_1K_*`) or "not priced" (each row's `pricing`).

**In `eval-compare`.** After the quality tables, a **Speed and cost** table per direction
shows A, B, B minus A and the change in percent for segment latency (p50, p95, end to end
and model time), calls per segment and cost per 1,000 segments. A rise of more than 25%
(`--guardrail`) in a latency or cost measure is marked and listed under **Guardrail**:
report it with the quality it bought (PAR-198). These are run-level numbers with no
significance test, since latency moves with things a resample of items cannot see. A run
without `speed.json` is rebuilt from `results.jsonl`, or shows "–".

Speed is not part of the scoring method (PAR-188): it never enters a scorecard or the
overall score. No speed targets are set yet; they come after the first baseline run.

## Document context

`--modes document`, or a feature set with `summary`, `defined_terms` or `window`
(PAR-155), runs the document-context features the way a whole document is translated:

- **Order.** A document is the full test set's items for one `doc_id` and direction, in
  file order. A `--limit` run still sees the right neighbours.
- **Window.** The items of one (variant, document, direction) run in order, as one
  chain, because each item's previous targets are the model's own outputs for the items
  before it, never the references. Chains run in parallel, so the work in flight is at
  most the number of chains, and results do not depend on `--concurrency`.
  `PARLANCE_WINDOW_SIZE` (2) sets the window.
- **Refused.** `window` is refused on a fixed subset (`.s`/`.m`), which drops
  neighbours, and on test sets of unrelated sentences (vi-v0.1, th-fleurs-v0.1).
- **Cost.** The summary and defined-term calls are made once per document, direction and
  model. Their cost is charged to the first item of each variant's document, so Δ cost
  per segment includes it. A failed call is not cached: each item that asks again pays
  for its own request.
- **Manifest.** `document_context` holds each document's summary and defined terms.

**Term consistency.** Every summary has a consistency table. For each glossary or
defined term found in two or more items of a document, it counts how many outputs use the
same rendering, and reports the share of terms rendered one way. Each public test set is
one document per direction, so the table covers one document.

## Run with a local model

Personal and health data often must not leave your servers. Parlance calls
every model through LiteLLM, so a model on your own machine (Ollama, vLLM,
LM Studio) needs only two settings:

```bash
PARLANCE_LLM_MODEL=ollama_chat/qwen3:8b
PARLANCE_LLM_API_BASE=http://localhost:11434
```

To measure what a local model loses against the cloud model, and how much
glossary and memory win back, run both in one eval. The summary then adds a
**Model comparison** table with intervals:

```bash
uv run parlance eval --set data/public/v0.2/test_set.jsonl \
  --modes plain,glossary,full --models ollama_chat/qwen3:8b \
  --glossary-csv data/public/v0.2/glossary.csv \
  --memory-file data/public/v0.2/translation_memory.csv
```

**[Integrating a local LLM](local-llm.md)** is the full guide. It
covers server setup, timeouts, the smoke test, comparing with the cloud
model, cost for local models, numbering failures, the HTTP API, what the
manifest records, a settings reference and troubleshooting. Results for
`qwen3:8b` are under [Local model vs cloud model](results.md#local-model-vs-cloud-model).

## Public test set

[`data/public/v0.2/`](../data/public/v0.2/README.md) (`oic-insurance-acts`) has
622 items (311 en→th, 311 th→en) from the Life Insurance Act B.E. 2535: the
Thai text and the Office of Insurance Commission's English translation,
aligned section by section. It comes with a 28-term glossary and 59
translation memory pairs from other documents (the No. 4 amending Acts).
The sources are public law (Thai Copyright Act s.7) and every file's URL,
checksum and licence basis is in `sources.json`. Every item is **reviewed,
by an LLM, not a native speaker**: two ChatGPT reviewers, Cohen's κ 0.76 on
a 120-item overlap; 18 items were rejected and 29 fixed. See the dataset
README for the review and the set's limits (statute text only,
sister-document memory). [`v0.1`](../data/public/v0.1/README.md) is the same
build before review (640 items), kept frozen so its results stay
reproducible.

```bash
uv run parlance eval --set data/public/v0.2/test_set.jsonl --modes plain,glossary,full \
  --glossary-csv data/public/v0.2/glossary.csv --memory-file data/public/v0.2/translation_memory.csv
```

Three more sets test other languages and general text. All are **unreviewed**:
no native speaker and no LLM has checked them, and their glossaries are drafts.

| Folder | Dataset | Languages | Items | Source | Review |
|---|---|---|---|---|---|
| [`ja-v0.1`](../data/public/ja-v0.1/README.md) | `jlt-insurance-acts@0.1` | en↔ja | 668 (334 per direction), 23-term glossary, 391 memory pairs | Insurance Act (Act No. 56 of 2008) with the Ministry of Justice's unofficial English, Japanese Law Translation database (PDL 1.0) | unreviewed |
| [`vi-v0.1`](../data/public/vi-v0.1/README.md) | `fleurs-vi-en@0.1` | en↔vi | 694 (347 per direction), 26-term glossary, 149 memory pairs | FLEURS / FLoRes-101 sentences, **general domain** (news, travel; no redistributable English insurance text was found), CC BY-SA 4.0 | unreviewed |
| [`th-fleurs-v0.1`](../data/public/th-fleurs-v0.1/README.md) | `fleurs-th-en@0.1` | en↔th | 698 (349 per direction), 22-term glossary, 148 memory pairs | FLEURS / FLoRes-101 sentences, **general domain** (news, travel, encyclopedia): the general-domain counterpart of the Thai insurance sets (PAR-109), CC BY-SA 4.0 | unreviewed |

### Test set sizes

A full run is the most precise but costs about an hour and USD 8 (Claude in
three modes plus Google). Two smaller fixed versions sit next to it:

| Size | File | Items (per direction) | Time | Cost | Reliably shows a difference of | Use for |
|---|---|---|---|---|---|---|
| S | `test_set.s.jsonl` | 50 (25) | ~5 min | ~USD 0.65 | ~3–4 chrF | checking a change broke nothing |
| M | `test_set.m.jsonl` | 150 (75) | ~15 min | ~USD 2 | ~2 chrF | everyday comparisons of settings or models |
| L | `test_set.jsonl` | 622 (311) | ~64 min | ~USD 8 | ~1 chrF | published results |

Time and cost are for the baseline's modes; without Google, about 40% less.
S and M mirror the full set by direction, by whether an item has glossary
terms and by whether translation memory finds a match for it, and S is
inside M. They are fixed (seed and hashes in `subsets.json`), so runs on the
same size compare over time; the summary names the subset. Swap the file in
`--set` to use one:

```bash
uv run parlance eval --set data/public/v0.2/test_set.m.jsonl --modes plain,glossary,full \
  --glossary-csv data/public/v0.2/glossary.csv --memory-file data/public/v0.2/translation_memory.csv
```

`--limit N` is not a substitute: it takes the first N items, which are all
en→th from the start of the Act. Regenerate the subsets with
`uv run parlance dataset subset data/public/v0.2/test_set.jsonl` (sizes and
seed are options); don't edit them by hand.

### Tuning set and held-out set

Quality tuning (PAR-198) changes prompts, context and models against a **tuning set** and
checks the outcome on a **held-out set** that tuning never sees (PAR-199):

| Set | File | Items (per direction) | Drawn from | Use for |
|---|---|---|---|---|
| Tuning | `test_set.tuning.jsonl` | 100 (50) | M | every tuning experiment; one item ≈ 2% per direction |
| Held-out | `test_set.held_out.jsonl` | 50 (25) | the full set minus M | **milestones only** (after tuning round 1, round 3 and model selection) |

Every item has a mirrored twin in the other direction with the same text, so the
held-out set leaves out an item when its base id (the id without `-en-th` / `-th-en`) is
in M, or when its source or reference equals any M item's text. It therefore shares no
item, source or reference text with S, M or the tuning set. Both sets are stratified
within each direction like S/M, and `split.json` records the seed, hashes and item ids,
so the split can be carried over to a later version of the test set. Report the two
directions separately; never average them. Looking at held-out results between
milestones turns the held-out set into a second tuning set, so don't.

Regenerate with `uv run parlance dataset split data/public/v0.2/test_set.jsonl` (after
`dataset subset`); `tests/unit/test_corpus_split.py` checks the committed files match a
fresh draw. The run summary names the set, and `window` is refused on both, as on S/M.

### Faster runs

`--concurrency N` keeps up to N model calls in flight at once instead of one
(the default). Results are written in item order and are the same as a
sequential run's, so metrics and significance tests don't change; only the
progress lines come out in the order calls finish. The manifest records the
value.

A call that hits a provider rate limit (HTTP 429) waits and is retried, up to
6 times, with exponential backoff and jitter (2 s, 4 s, 8 s, … up to 60 s);
other errors are recorded per item as before. The summary's **Concurrency**
line counts the retries. Many retries mean the run is faster than your
account's limit allows; lower `--concurrency`.

| Model | Start with | Why |
|---|---|---|
| Cloud (e.g. `anthropic/claude-sonnet-5-5`) | `--concurrency 8` | Each call mostly waits on the network. Raise it while the run gets faster and rate-limit retries stay few. |
| Local, one GPU (Ollama) | `--concurrency` = `OLLAMA_NUM_PARALLEL` (default 1) | The server runs that many requests at once and queues the rest. Raising `OLLAMA_NUM_PARALLEL` multiplies the context memory. See [docs/local-llm.md](local-llm.md#parallel-requests). |

```bash
uv run parlance eval --set data/public/v0.2/test_set.m.jsonl --modes plain,glossary,full   --glossary-csv data/public/v0.2/glossary.csv --concurrency 8
```

How v0.1 is built from its sources (`dataset download`, `dataset build`) and
how v0.2 adds the review are in the dataset READMEs.

Review round trip (`dataset review-export`, `review-import`,
`review-agreement`) and the decisions reviewers make are described in
[`docs/dataset-review-guideline.md`](dataset-review-guideline.md). How
sources are chosen and aligned: [ADR 0007](adr/0007-public-test-set-from-oic-insurance-law.md).
