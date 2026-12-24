# A source-aware meaning check on naturalize rewrites (PAR-237)

PAR-237 (epic PAR-230). PAR-221 found that the `naturalize` rewrite changes the legal
meaning of some sentences ("jointly liable" → "jointly and severally liable"), and that
the L1/L2 guard catches none of them, because every number, term and negation is kept.
This adds a check that sees the source: after the guard, a model is shown the source, the
draft and the rewrite of each accepted segment, and a rewrite that says something the
source does not, or drops or changes something the draft kept, keeps its draft.

> **Scope.**
> - **The measurement replays PAR-221's recorded rewrites** (run `20261220T044639Z`,
>   `oic-insurance-acts` v0.3 tuning set, statute text, variants 2 and 3, 282 accepted
>   rewrites). No translation was re-run: the drafts differ from run to run, so the bad
>   rewrites would not come back.
> - **The references play no part.** The labels are readings of source, draft and
>   rewrite. The th→en readings are **Claude's (LLM-graded)**, not a native or legal
>   reviewer's, and the checker is also an LLM. The **en→th flags were not read**: they
>   are reported as counts only (the PAR-221 grader split: the owner grades en→th).
> - **The prompt was revised once after reading the first pass's rejections on these
>   same items** (see [method](#method)), so the false-rejection figures are in-sample.
>   PAR-233's general Thai run gives an out-of-sample flag rate, but no labels.

## Result

**The meaning check on Opus 5.5 rejects all five meaning changes PAR-221 read by hand,
in 3 of 3 calls each, for $2.7 per 1,000 checked rewrites. On th→en it flags 18
rewrites: 9 real changes (every one found by either model), 5 borderline and 4 false.
The existing critic misses one of the five, at nearly three times the cost. The check is
now part of the naturalize pass, on Opus by default. Naturalness with the check on was not
re-measured: it holds back 29 of PAR-221's 179 accepted th→en rewrites, and PAR-221's win
rate of 81 is from before it.**

| Done when (PAR-237) | Result |
|---|---|
| Rejects the four th→en rewrites read by hand in PAR-221 and the invented clause in `life-act-s115-i03-th-en` | **Met.** 5 of 5, and 3 of 3 calls on each (Opus). Sonnet also 5 of 5 (one call). |
| False rejections reported | th→en (LLM-graded), of 179 accepted rewrites: **13 false (7.3%)**, 4 false flags and 9 neighbours of a flag where nothing crossed the boundary; 5 borderline flags; 2 neighbours rightly held back. en→th: 8 flags and 5 neighbour rejections, not read. |
| Added cost per segment reported | $2.71 per 1,000 checked rewrites, $1.92 per 1,000 translated segments (the rewrite itself adds $1.2–2.2). One extra call per request with an accepted rewrite. |

### The candidates

| Candidate | Must-reject caught | th→en flags: real / borderline / false | en→th flags | Rejected with neighbours (of 282) | USD per 1,000 checked | Calls |
|---|---|---|---|---|---|---|
| Critic, Opus 5.5 (`critique.v2` on draft and rewrite; rejects a new major or critical accuracy error) | 4 of 5 (misses `s87`) | 5 flags, not labelled | 2 | 11 | 7.78 | 2 per item |
| Meaning check, Sonnet 5.5 | 5 of 5 | 26: 7 / 8 / 11 | 11 | 71 | 0.98 | 1 per item |
| **Meaning check, Opus 5.5** | **5 of 5 (3 of 3 calls)** | **18: 9 / 5 / 4** | 8 | 42 | 2.71 | 1 per item |

"Real" is a change in what the source says (a scope, a legal category, a modality, an
added or dropped clause); "false" is the same meaning (an implied actor named, a redundant
word dropped, wording moved to the neighbouring segment, an equivalent phrase). Labels per
segment: [`labels-th-en.json`](labels-th-en.json).

- **Why Opus.** It finds every real th→en change either model found, including two Sonnet
  passed (`s14.2` "the amalgamation shall be in accordance with" → "companies shall
  amalgamate"; `s77` "within two months before expiry" → "no earlier than two months
  before"), and makes a third of Sonnet's false flags. It also keeps the translator
  (Sonnet) from checking its own rewrite. Sonnet costs a third as much; set
  `PARLANCE_NATURALIZE_MEANING_MODEL` to use it, or leave it empty for the translator's
  model.
- **The real changes beyond the five,** three items PAR-221 did not list: `s55` "placed under control" → "supervision" (a
  different regulatory measure), `s14.2` above, `s77` above, and the same "jointly and
  severally" change in variant 3. None was caught by a gate.
- **The false flags** name an actor the source leaves implied ("the broker", "the
  company must take"), or read "including" as narrowing. The borderline ones add "all"
  to "entries", "establish and" to "maintain", or turn "actual and proper" into "true and
  accurate".
- **The critic is not enough:** it marked `s87`'s narrower "appointment, removal" minor,
  and it needs two calls (draft and rewrite) to tell a new error from an old one.

### Out of sample: general Thai (PAR-233's FLEURS run)

On the 150 accepted en→th rewrites of PAR-233's run `20261220T134934Z` (general domain,
unreviewed), Opus flags **30 (20%)**, 36 with neighbours, for $4.34 per 1,000 checked
rewrites ($3.83 per 1,000 segments; FLEURS rewrites are longer and nearly all accepted).
Sonnet flags 36. The flags were not read. They agree with PAR-233's naturalness judge,
which marked each side for a meaning change: on variant 2, 13 items flagged by both, 6 by
the check only, 1 by the judge only; on variant 3, 6, 5 and 1. So on general text the
check would hold back about one rewrite in five, matching what the judge already saw:
the rewrite changes meaning there too.

On PAR-221's set the judge flagged 6 items (both variants) that the check passed: `s18`
("with any person" dropped, labelled false above), `s86` (a defined short form "(the
'Commission')" added; not labelled, as neither model flagged it) and two en→th items where the rewrite names the company or "the
authorities" as the actor, which the prompt treats as no difference.

## The neighbour rule

A rewrite may move wording from one segment into the next. Statute segments are often
fragments of one sentence (`s74`: "…, written" / "notice must be given…"). If one of two
neighbours keeps its draft and the other its rewrite, the moved wording is lost or said
twice, or the sentence breaks. So a meaning rejection spreads over its run of neighbouring
accepted segments (`meaning:neighbour`).

The rule spreads over the whole run, not one segment each way: reverting a neighbour makes
a new draft/rewrite edge further on, which can break in the same way. In `s87` variant 2,
seg1's draft ends "In entering into the employment contract with the manager," and seg2's
rewrite has taken that clause in; reverting seg1 alone would say it twice.

What it cost here: Opus's 26 flags become 42 rejections. Of the 16 neighbours held back,
2 were needed: seg1 of `s88-intro`, where a kept rewrite next to a reverted draft breaks
the sentence (variant 3: "…shall conduct regular internal audits, conducted, and with
account books…"; variant 2: "…conduct regular internal audits, and with account
books…"). In the other 14 (9 th→en, 5 en→th, all of `s07`'s from one flag) nothing
crossed the boundary next to the flag. This reading rests on drafts cut by alignment:
every run the rule spread over is one. A spread that looks for wording that crossed, or a
second call on the neighbours, would keep most of those 14; not done.

## Method

- **What is checked:** each segment whose rewrite the guard accepted, after the
  per-segment guard and before the whole-text check, so the document check sees only what
  survives. One call per request, numbered, in segment order; a gap between two segments
  that are not neighbours is marked. The rewrite's own segments are shown together, so
  wording moved between neighbours is not a difference.
- **Prompt (`meaning_check.v1`)**: report only a difference the rewrite has and the draft
  does not (`added`, `dropped`, `changed`), so a draft's own error never rejects its
  rewrite. Not differences: voice, order, structure, a synonym of the same scope, an
  error the draft already had, naming an actor the text makes clear, and dropping a word
  that adds nothing. A familiar set phrase must mean exactly what the source says. The
  last line for a number counts.
- **One revision.** The first pass (Sonnet, an earlier wording) flagged 47 and failed 15
  rewrites with a parse error: the model wrote "[1] changed: …", then corrected itself and
  listed final answers. The parser now takes the last line per number, and the prompt
  says so; it also gained the implied-actor, redundant-word and neighbouring-segment
  rules after reading those rejections, where most false flags were of those kinds.
- **Drafts per segment.** The run keeps the whole draft only, so it was cut back into
  segments: segments the rewrite did not change anchor the cut, and a run of neighbouring
  rewrites is split where each piece best matches its rewrite. In 157 of 282 rewrites the
  draft was cut this way; Opus flags 10 of those 157 and 16 of the other 125, so the cut
  does not inflate the flags.
- **Genre:** the replay passes the item's domain ("insurance"); the pipeline passes the
  document summary when the request has one.
- **Failures:** an answer that cannot be read keeps every draft of the call
  (`meaning_check_error`); a rate limit is raised to the eval, which retries the item.
  No call failed in these runs.

## Cost

| Step | Cost (USD) |
|---|---|
| Sonnet, first pass (earlier wording) | 0.23 |
| Sonnet, Opus and the critic on PAR-221's 282 rewrites | 3.23 |
| Opus, 2 repeats on the 5 must-reject items | 0.09 |
| Opus and Sonnet on PAR-233's 150 rewrites | 0.81 |
| **Total** | **about 4.4** |

## Reproduce

```bash
R=docs/results/2026-12-20-naturalize-meaning-check-oic-v0.3/replay.py
for run in runs/20261220T044639Z runs/20261220T134934Z; do       # PAR-221, PAR-233
  uv run python $R extract $run
  uv run python $R check $run meaning@anthropic/claude-opus-5-5 --concurrency 6
  uv run python $R check $run meaning@anthropic/claude-sonnet-5-5 --concurrency 6
done
uv run python $R check runs/20261220T044639Z critic@anthropic/claude-opus-5-5 --concurrency 6
uv run python $R check runs/20261220T044639Z meaning@anthropic/claude-opus-5-5 --repeat 2
uv run python $R check runs/20261220T044639Z meaning@anthropic/claude-opus-5-5 --repeat 3
uv run python $R report runs/20261220T044639Z
uv run python $R report runs/20261220T134934Z
```

The answers are cached in the git-ignored `runs/<id>-meaning/`, with a sheet of the
flagged segments' text to read by hand.

## Files

- **[`replay.py`](replay.py)**: rebuilds source, draft and rewrite per accepted segment,
  calls the candidates, and writes the tables.
- **`tables-<run>.json`**: per candidate, recall on the must-reject items (and across
  repeats), flags and rejections per variant and direction, flag rate on cut and uncut
  drafts, cost and tokens per checked rewrite.
- **`verdicts-<run>-<candidate>.jsonl`**: one line per checked rewrite: item, variant,
  segment, reason, and the reason with the neighbour rule. Ids and reasons only, no text.
- **[`labels-th-en.json`](labels-th-en.json)**: the hand-read th→en labels (LLM-graded).
