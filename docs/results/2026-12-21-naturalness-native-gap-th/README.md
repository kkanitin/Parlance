# Naturalness: the gap to native Thai on statute and general text (PAR-231)

PAR-231 (epic PAR-230). PAR-221 and PAR-233 compared our en→th outputs with each other.
They never compared them with text a Thai writer wrote, so they could not say how far from
native our output is. This run asks the naturalness judge to compare our output with
native Thai in two genres:
- **statute:** the Thai Life Insurance Act;
- **general:** encyclopedia prose written in Thai.

It also tests whether the judge might simply remember the native text.

> **Scope.**
> - **Statute:** `oic-insurance-acts` v0.3, the 50 en→th tuning items, from PAR-221's run.
>   The Thai references are the original Act, so they are native text. They were
>   **reviewed by an LLM, not a native speaker** (v0.2's review). The English sources are
>   human translations of the Act.
> - **General:** `th-native-general` v0.1 (`data/public/th-native-general-v0.1/`, new in
>   this story). It has 48 paragraphs from 8 Thai Wikipedia featured articles on Thai
>   subjects, with no royal vocabulary and no context (see [revision](#revision)). It is **unreviewed**: the paragraphs were chosen by rule, read by Claude, and
>   not checked by a native speaker. It is licensed CC BY-SA 4.0. It is used in a **round
>   trip**, and its English sources are Parlance's own machine translations.
> - **The naturalness judge is an LLM** (Opus 5.5, `naturalness.v1`).
>   - On PAR-221's en→th spot check it agreed with the project owner on 6 of 9 decided
>     items. That was a self-review, not an independent native review.
>   - **Added later (PAR-232): it is [not trusted for en→th](../2026-12-21-naturalness-judge-check-th/README.md).**
>     It agreed with the owner on 14 of 24 decided items and over-credited rewrites. That
>     check had no native text in it, so the gap below is untested, and may be inflated.
> - **Likely seen in training:** the Act and Wikipedia both. See the
>   [recognition probe](#recognition-probe).
> - **No quality claim is made.** Native text winning means "reads more native to this
>   judge", not "is a better translation".

## Result

**Native Thai reads clearly more native than our en→th draft in both genres.** The
intervals overlap, so the run shows no difference between the genres.
- **Statute:** the draft wins 17.7 [10.0, 26.0] against the original Act.
- **General:** the draft wins 10.4 [4.2, 18.1] against native Wikipedia prose.
- **Room to parity (50):** about 32 points on statute and 40 on general.

**The general rewrite (`naturalize`, variant 2) takes none of the statute room and a little
under half of the general room.**
- **Statute:** 18.3 [10.3, 27.3].
- **General:** 27.8 [17.4, 38.9]. The interval still lies below 50 (p = 0.001).

The judge cannot recall either native text from its opening words any better than it can
continue our own output, so **memory does not explain the native wins**.

| Done-when (PAR-231) | Result |
|---|---|
| Native win rate against our draft, statute and general en→th, separately, with intervals | Our draft's win rate against native text: statute **17.7 [10.0, 26.0]**, general **10.4 [4.2, 18.1]**. Both p < 0.001 against no preference. The native win rate is 100 minus these: 82.3 and 89.6. See [naturalness](#naturalness). |
| How much room each genre has, and whether recognition could explain it | **Room:** about 32 points to parity on statute and 40 on general. The rewrite closes a little under half of the general gap and none of the statute gap. **Recognition:** the probe finds no recall. On statute, continuations of the Act score chrF 38.1 [33.7, 42.2], against 37.6 [34.3, 40.8] on our own output. On general they score 28.6, against 29.1. See [room](#room-by-genre) and [recognition probe](#recognition-probe). |
| The new set's licence evidence is committed with it | Each article in `data/public/th-native-general-v0.1/articles.json` records its pinned revision, its licence (CC BY-SA 4.0), its attribution and why it counts as native Thai. The [dataset card](../../../data/public/th-native-general-v0.1/README.md) has the details, and `tests/unit/test_round_trip.py` checks them. |

## Setup

**Statute: no new translation.** This reuses PAR-221's run `20261220T044639Z`, made with
Sonnet 5.5 at temperature 0 on `translate.v3`.

| Variant | Features | Note |
|---|---|---|
| 1, draft | `domain,glossary,register,context,memory,stable_prefix` | the set's glossary and memory |
| 2, rewrite | variant 1 + `naturalize` (`naturalize.v2`, no pack) | from before PAR-237, so no meaning check |

**General: a round trip** through `th-native-general` v0.1, translated with Sonnet 5.5 at
temperature 0 on `translate.v3`:

| Leg | Direction | Run | Features |
|---|---|---|---|
| Forward | th→en | `20261221T024618Z` | `register,context,stable_prefix` |
| Back | en→th | `20261221T024705Z` | variant 1: the same features; variant 2: + `naturalize` |

- The set has no glossary, memory or domain profile.
- **No item has context,** so the `context` feature does nothing on this set. The
  paragraphs are a sample, not consecutive, so the paragraph before one in the set is no
  context for it. The statute items keep theirs.
- Variant 2 now runs PAR-237's meaning check by default. It kept 89 of the 128 rewritten
  segments and rejected 39: 38 of them for meaning, 24 of those 38 as neighbours of a
  flagged segment, and 1 for an omission.

**Judge:** `eval-naturalness --against-reference`, Opus 5.5, `naturalness.v1@f6c6b862`,
3 repeats per item, order shuffled from seed 20261107.
- **Genres:** "insurance legislation" for statute and "encyclopedia article" for general.
- **Statute:** run with the new `--pair en->th`. The th→en references are translations,
  so judging them would say nothing about native text.

**Why a round trip for general text, and how fair it is.** There is no human English
translation of these articles. The fair counterpart of the statute comparison is
therefore a round trip, and the statute comparison is effectively one too:

| Genre | First leg (Thai to English) | Second leg (English to Thai) |
|---|---|---|
| Statute | the official English, a human translation of the native Act | our pipeline |
| General | our pipeline | our pipeline |

The general gap may be inflated by the machine first leg:
- **Errors carry over.** The return leg inherits the first leg's errors and its English
  phrasing.
- **The judge's source is machine English.** It judges both texts against the English
  source, and that source is machine-made.
- **Meaning flags hint at it.** The judge flags meaning changes on general text somewhat
  more often than on statute, for the native side as well (21–29% against 18–20%). The
  source fits neither Thai text well.

So read the general win rate as a bound: the gap is at most this large for a single
translation. No forward output keeps Thai script.

**Paragraph length.** The general paragraphs are longer than the statute items: a median
of 367 characters, against 188.

## Naturalness

B is our output, A is the native text. B's win rate counts a tie as half.
- **Interval:** a bootstrap over items.
- **p:** tests against no preference (50).
- **"Meaning %":** the share of items whose text the judge said changes the meaning, in
  at least half the repeats.

| Genre | B | Items | B win rate | Interval | p | Ties % | First shown won % | Meaning % native | Meaning % ours | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| statute | 1, draft | 50 | **17.7** | [10.0, 26.0] | <0.001 | 3.3 | 64.8 | 20.0 | 8.0 | **native reads more native** |
| statute | 2, rewrite | 50 | **18.3** | [10.3, 27.3] | <0.001 | 3.3 | 66.2 | 18.0 | 6.0 | **native reads more native** |
| general | 1, draft | 48 | **10.4** | [4.2, 18.1] | <0.001 | 0.0 | 40.3 | 29.2 | 33.3 | **native reads more native** |
| general | 2, rewrite | 48 | **27.8** | [17.4, 38.9] | 0.001 | 0.0 | 43.8 | 20.8 | 25.0 | **native reads more native** |

- **Position bias on statute.** The text shown first won about 65% of the decided answers
  on statute, against about 42% on general. The order is shuffled per item and repeat, so
  this widens the interval and does not tilt the win rate. It may still mean the judge
  decides statute pairs less firmly.
- **Few ties:** 0–3%. The judge almost always finds one text more native.
- **The meaning flags on native text are not errors in the native text.** The judge sees
  the English source, and on statute that is a translation of the Act, not the text the
  Act was written from. Where the English is loose, the native Thai looks as if it "changes
  the meaning". On general text the source is machine English, so both sides are flagged
  more.

## Room by genre

Parity (50) means the judge cannot tell our output from native text. The room is the
distance from our win rate to 50.

| Genre | Draft | Room | Rewrite | Room left | Share closed by the rewrite |
|---|---|---|---|---|---|
| statute | 17.7 | 32.3 | 18.3 | 31.7 | about none |
| general | 10.4 | 39.6 | 27.8 | 22.2 | a little under half (17 of 40 points) |

- **The general draft is at least as far from native as the statute draft.** Its point
  estimate is lower, but the intervals overlap (10.0 to 18.1), so the run shows no
  difference between the genres. Statute text has no less room than general text, so
  that is not why the general rewrite fails on statute.
- **This matches the earlier own-draft results.** On general Thai the rewrite beats its own
  draft (PAR-233: 88.2 on FLEURS) and moves toward native here. On statute it does neither
  (PAR-221: 55.7 against its own draft). What the general rewrite does not know about
  statute Thai is the gap PAR-234 and PAR-235 (genre conventions) are meant to close.
- **The two genres were judged with different genre strings,** so part of any difference
  between them could be the judge's instruction. Within a genre the comparison is clean.

## Recognition probe

**Question:** does the judge prefer the native text because it has read it before? The
probe (`recognition_probe.py`) gives Opus 5.5, the judge's model, the opening third of
each native text and asks it to continue the passage word for word if it knows it,
otherwise to guess. Each continuation is cut to the length of the true remainder and
scored with chrF against it.

**Control:** the same probe on our variant 1 output for the same items. The model cannot
have seen that output, but it says the same thing. The control shows how much of the rest
a model can guess from the content alone. Statute texts under 60 characters are left
out, leaving 42 of 50.

| Genre | Text | Items | chrF of the continuation | Interval | Recalled % (sentence chrF ≥ 50) |
|---|---|---|---|---|---|
| statute | native (the Act) | 42 | 38.1 | [33.7, 42.2] | 14.3 |
| statute | our output (control) | 42 | 37.6 | [34.3, 40.8] | 9.5 |
| general | native (Wikipedia) | 48 | 28.6 | [26.6, 30.6] | 0.0 |
| general | our output (control) | 48 | 29.1 | [27.3, 31.0] | 0.0 |

**No sign of recall.**
- **Statute:** the model continues the Act no better than our translation of it, and the
  intervals overlap.
- **General:** it continues the Wikipedia paragraphs no better than our output, and no
  item on either side reaches the recall threshold.
- **The "recalled" statute items** (6 native against 4 control) are formulaic text:
  - penalty and transitional sections that list section numbers (s98, s119). Our output
    scores high on s119 too (61.6).
  - three items of lists (`(๑)` to `(๓)` of s27/5, s85/2 and s87/2). On two of them our
    output scores far lower (about 17 against 50–58). That could be a little recall of the
    Act's wording, or the Act's fixed list formulas, which our translation does not use.

  Two items of 42 cannot explain the Act winning about 82% of the judgements.

**Limits:**
- **Recognising is not reproducing.** A model could recognise a text without reproducing
  it, so the probe rules out verbatim memory, not familiarity.
- **chrF is a coarse measure of recall.**
- **The probe uses the judge's model, but not its prompt.** In judging, the model sees
  both texts and the source.

## Revision

The general results were rerun on 2026-12-21 after code review of PAR-231 found two faults
in the first round trip. The statute results are unchanged.

- **Royal vocabulary.** The set's rule was to leave out royal and monarchy vocabulary, as
  `lyrics-native-v0.1` does, so the return leg is never asked to write royal register. The
  first build's word list was too short, and 7 of the 48 paragraphs still had such words,
  for example "ในสมัยรัชกาลที่ 5" and "หม่อมเจ้า". The full list (in the
  [dataset card](../../../data/public/th-native-general-v0.1/README.md)) and a rule against
  repeated paragraphs gave a new draw: 13 paragraphs are the same, and 35 are new.
- **Wrong context.** Each paragraph had the previous paragraph in the set as context, but
  the paragraphs are a sample, so that was usually text from another part of the article.
  Paragraphs now have no context, in both legs.

| General | First run (`20261221T021336Z`) | This run (`20261221T024705Z`) |
|---|---|---|
| Draft vs native | 16.0 [7.6, 25.0] | 10.4 [4.2, 18.1] |
| Rewrite vs native | 34.0 [22.2, 47.2] | 27.8 [17.4, 38.9] |
| Probe, native vs control (chrF) | 27.9 vs 31.1 | 28.6 vs 29.1 |

The conclusions hold. Native text wins clearly, the rewrite closes a little under half of
the general gap, and the probe finds no recall. The paragraphs and the context both
changed, so the run cannot say how much of the drop comes from each.

## Caveats

- **The general set is small and unreviewed.** It has 48 paragraphs from 8 articles, so
  items within an article are not independent, and the interval treats them as if they
  were. The articles count as native on article-level evidence (see the dataset card), not
  paragraph by paragraph.
- **The general result is a round trip** with a machine first leg. It is an upper bound on
  the gap, not a single-translation measure ([setup](#setup)).
- **The two rewrites differ.** The statute rewrite (PAR-221) ran without PAR-237's meaning
  check, and the general one ran with it. The draft comparison, the main result, is
  unaffected.
- **The Thai translationese pack misreads this genre.** The unreviewed `th.v1` counts 6.9
  hits per 1,000 English words on the native Wikipedia text and 2.4 on our draft. On
  statute the two are about level (2.7 and 3.1). The regexes count constructions that
  native encyclopedic Thai uses freely, so on general text the pattern rate is no proxy
  for translationese. PAR-238 (native review of the pack) should look at this.
- **The judge is an LLM that failed its check against a native reader on en→th**
  (PAR-232: 14 of 24 decided items).

## Cost

| Step | Cost (USD) |
|---|---|
| Judge, statute, variants 1 and 2 against the Act (300 calls) | 3.48 |
| First general round trip and probe, superseded (see [revision](#revision)) | 7.89 |
| Forward leg, general, th→en (48 items) | 0.17 |
| Return leg, general, variants 1 and 2 (rewrite and meaning check included) | 1.23 |
| Judge, general, variants 1 and 2 against native (288 calls) | 3.79 |
| Recognition probe, general (96 calls) | 1.39 |
| **Total** | **about 18.0** |

The plan estimated $6–7, with a $10 budget. The probe cost five times its estimate,
because long Thai continuations from Opus are expensive, and the general half was run
twice. The statute half of the first probe (84 calls) is included in the superseded row,
because its cost was not recorded apart.

## Reproduce

```bash
# Statute: PAR-221's run, judged against the Act, en->th only
V1='llm[domain+glossary+register+context+memory+stable_prefix]'
V2='llm[domain+glossary+register+context+memory+naturalize+stable_prefix]'
for V in "$V1" "$V2"; do
  uv run parlance eval-naturalness runs/20261220T044639Z --against-reference --variant "$V" \
    --pair 'en->th' --genre "insurance legislation" --concurrency 4
done
# General: build the native set, then the round trip
uv run python -I data/public/th-native-general-v0.1/build_articles.py
uv run parlance dataset round-trip-forward data/public/th-native-general-v0.1/articles.json
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run parlance eval \
  --set data/public/th-native-general-v0.1/test_set.forward.jsonl \
  --features register,context,stable_prefix --target-locale en-US \
  --glossary-csv data/glossary.csv --concurrency 8                     # 20261221T024618Z
uv run parlance dataset round-trip-back runs/20261221T024618Z \
  --variant "llm[register+context+stable_prefix]"
PARLANCE_DOCUMENT_TEMPLATE_VERSION=v3 uv run parlance eval \
  --set data/public/th-native-general-v0.1/test_set.back.jsonl \
  --features register,context,stable_prefix --features register,context,stable_prefix,naturalize \
  --target-locale en-US --glossary-csv data/glossary.csv --concurrency 8   # 20261221T024705Z
for V in 'llm[register+context+stable_prefix]' 'llm[register+context+naturalize+stable_prefix]'; do
  uv run parlance eval-naturalness runs/20261221T024705Z --against-reference --variant "$V" \
    --genre "encyclopedia article" --concurrency 4
done
uv run python docs/results/2026-12-21-naturalness-native-gap-th/recognition_probe.py   # both
# genres; the rerun probed only `general`, keeping the statute half
```

The statute judgement used the code at Git `46dd87a`. The general round trip used the
code at Git `9b89a52`, plus this folder's script.

## Files

| Path | What |
|---|---|
| `statute-oic-v0.3/naturalness/` | The two statute reports against the Act (`…__en-th.json`), their per-item rows (`.jsonl`) and pattern rates. Ids and numbers only. |
| `general-forward/` | The forward run's manifest, summary and speed. |
| `general-back/` | The return run's manifest, summary, speed and its naturalness reports, rows and pattern rates. |
| `recognition_probe.py` | The probe script. |
| `recognition_probe.json` | The probe's model, seed, per-item sentence chrF and item ids. No text. |
