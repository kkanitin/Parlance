# Naturalness judge: sanity check and baseline on song lyrics (PAR-218)

PAR-218 adds a pairwise naturalness judge (`eval-naturalness`, see
[evaluation](../../evaluation.md#naturalness)). Before the judge measures anything, it has
to prefer native text over our translations of it. This run checks that on song lyrics,
and it records the current pipeline's baseline for the rest of PAR-217.

> **Scope.**
> - Song lyrics only: public-domain English and Thai lyrics,
>   [`lyrics-native-v0.1`](../../../data/public/lyrics-native-v0.1/README.md).
> - The set is **unreviewed**. No native speaker or LLM checked the texts.
> - The judge is an LLM (Opus 5.5). It has not been calibrated against a person on
>   naturalness. That is the native-speaker spot check PAR-217 still needs.
> - This is a round trip, not a single translation (see [the caveats](#caveats)).

## Setup

**Native text:** 22 songs and 65 stanzas.
- 10 English songs (48 stanzas). These measure the **th→en** return leg.
- 12 Thai songs (17 stanzas). These measure the **en→th** return leg.

**Round trip:** each native stanza was translated into the other language and back with
the same configuration. The judge then compared the back-translation (B) with the native
stanza (A).

**Configuration:** the tuned PAR-198 configuration, the "current pipeline", without the
parts lyrics have no data for.
- Sonnet 5.5, `translate.v3` document template (`PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3`),
  English targets as en-US.
- Features `register,context,stable_prefix`.
- No domain section, glossary or memory: the lyrics have none.

```bash
uv run parlance dataset round-trip-forward data/public/lyrics-native-v0.1/lyrics.json
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run parlance eval \
  --set data/public/lyrics-native-v0.1/test_set.forward.jsonl \
  --features register,context,stable_prefix --target-locale en-US \
  --glossary-csv data/glossary.csv --concurrency 8                     # 20261219T143152Z
uv run parlance dataset round-trip-back runs/20261219T143152Z \
  --variant "llm[register+context+stable_prefix]"
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run parlance eval \
  --set data/public/lyrics-native-v0.1/test_set.back.jsonl \
  --features register,context,stable_prefix --target-locale en-US \
  --glossary-csv data/glossary.csv --concurrency 8                     # 20261219T143245Z
uv run parlance eval-naturalness runs/20261219T143245Z --against-reference \
  --genre "song lyrics" --concurrency 4
uv run parlance eval-naturalness runs/20261219T143245Z --against-reference \
  --genre "song lyrics" --flatten-lines --concurrency 4
uv run parlance eval-score runs/20261219T143245Z --no-critic --glossary-csv data/glossary.csv
uv run parlance experiments record runs/20261219T143245Z
```

`data/glossary.csv` is the synthetic smoke glossary. It has no song-lyrics terms and is
passed only so that eval does not need Postgres.

**Judge settings:** Opus 5.5 (`naturalness.v1@f6c6b862`), 3 repeats per item, with the
order shuffled from seed 20261107.

**Pass rule, set before the run:** in each direction the native side must win, with the
upper bound of B's win-rate interval below 50.

## Results

B's win rate is how often our round-trip output read more native than the native stanza,
with a tie counting half. The interval is a 95% bootstrap over items.

| Layout | Pair | Items | B win rate | Interval | Ties % | First shown won % | Native changed meaning % | Ours changed meaning % | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| kept | en→th | 17 | 0.0 | [0.0, 0.0] | 0.0 | 39.2 | 11.8 | 11.8 | native reads more native |
| kept | th→en | 48 | 0.0 | [0.0, 0.0] | 0.0 | 41.0 | 4.2 | 6.2 | native reads more native |
| **flattened** | **en→th** | 17 | **0.0** | [0.0, 0.0] | 0.0 | 39.2 | 11.8 | 11.8 | native reads more native |
| **flattened** | **th→en** | 48 | **3.8** | [0.7, 8.0] | 4.9 | 43.1 | 2.1 | 6.2 | native reads more native |

All p < 0.001 against "no preference". No judge call failed and no answer was unusable.

**The sanity check passes in both directions.** On this set, the judge prefers the native
lyrics over our round-trip output almost every time. That is what the ticket asks of it.
It does not yet show that the judge detects translationese in text it has never seen: see
[recognition](#caveats).

**The flattened rows are the result to read.** The pipeline returns each stanza as one
prose paragraph, while the native lyrics keep their line breaks. So the first run (layout
kept) could have been won on layout alone. The control (`--flatten-lines`) puts both texts
on one line, and the native side still wins: 0% and 3.8%.

- **The judge is not choosing by position.** The text shown first won 39–43% of the time,
  close to the 50% expected from the shuffle. The native text was shown first slightly
  less often than ours by chance, which accounts for the lean below 50.
- **Meaning-change flags are a side signal.**
  - Native stanzas are sometimes flagged as "changing the meaning". Their "source" is our
    forward translation, so where the forward leg drifted, the native text looks unfaithful
    to it.
  - The flags are not used in the verdict.

**Baseline for PAR-217:** the current pipeline loses to native lyrics in 96–100% of
comparisons in both directions. A rewrite pass (PAR-220) is measured against this run's
outputs on the same items.

## Cost

| Step | Calls | Cost (USD) |
|---|---|---|
| Forward leg (Sonnet 5.5) | 65 | 0.23 |
| Return leg (Sonnet 5.5) | 65 | 0.16 |
| Judge, layout kept (Opus 5.5, 3 repeats) | 195 | 1.33 |
| Judge, flattened (Opus 5.5, 3 repeats) | 195 | 1.43 |
| **Total** | | **3.15** |

## Caveats

- **Round trip, not a single translation.** The return leg translates our own forward
  output, so errors and translationese from the forward leg carry into it. This is a
  strict test, and it says how far the pipeline is from native lyrics, not how a single
  translation of native text reads. Later changes are compared on the same round trip.
- **Small and unreviewed.** The Thai side has 17 stanzas. A ceiling result like this one
  passes even with an interval that wide, but a smaller gain later will need more items.
  The lyrics were collected by an LLM agent and checked by nobody.
- **Genre mismatch in the pipeline.** The register feature and `translate.v3` were tuned on
  statute text, and the pipeline flattens verse into prose. Part of the gap is the pipeline
  not treating lyrics as lyrics, which is exactly what PAR-217 is meant to fix.
- **The judge may recognise the lyrics.** Several of the songs are famous ("Amazing
  Grace", "Twinkle, Twinkle", "Scarborough Fair", "Danny Boy"), and some of the Thai
  lullabies are well known too. The judge has probably memorised some of them, so it may
  pick the canonical text because it recognises it, not because it reads more native. The
  flattened control removes the layout cue, but not this one.
  - The later comparisons in PAR-217 are not affected. PAR-220 compares our draft with our
    rewrite, both machine output, so recognition cannot pick a side. This baseline stays
    usable for them.
  - A cheap probe (asking the judge to continue each stanza from its first line) would
    show how many items it knows. It was not run.
- **The judge is uncalibrated against a person.** Self-preference is unlikely, since the
  judge (Opus) is not the translator (Sonnet). A native-speaker spot check (PAR-217, shared
  reviewer with PAR-42) is still needed.

## Files

Only ids, counts and scores are committed here. No lyric text is included: it stays in the
git-ignored `runs/`, and the native text is in the dataset.

- `forward-run/`: the manifest and summary of run `20261219T143152Z`.
  - Its chrF and flagging tables are meaningless: forward items have no reference.
- `back-run/`: the manifest, summary and scorecard (`eval-score --no-critic`) of run
  `20261219T143245Z`.
  - `naturalness/` holds both judge reports, per item and per direction.
- The experiment record: `experiments show 20261219T143245Z <other run>` in Postgres
  (`experiment_naturalness`, migration 0009).
