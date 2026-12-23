# Naturalness judge against the owner's blind picks, en→th (PAR-232)

PAR-232 (epic PAR-230) checks whether the pairwise naturalness judge (`naturalness.v1`)
can be trusted on en→th. PAR-221's spot check had only 10 en→th items: the owner and the
judge agreed on 6 of 9 decided items, every disagreement went the same way, and the judge
may have weighed a trailing `;`. PAR-231 and PAR-233 lean on this judge.

> **Scope.**
> - **The grades are the project owner's self-review,** a native Thai speaker who also
>   built the pipeline. It is not an independent native review.
> - **30 en→th items**, each the `naturalize` rewrite (B) against the draft it rewrote (A):
>   15 statute (`oic-insurance-acts` v0.3, PAR-221's run, leaving out PAR-221's 10 graded
>   items), 15 general (`fleurs-th-en` v0.1, PAR-233's run). Only pairs whose two texts
>   differ.
> - **The judge's verdicts are the ones already recorded** for those runs (Opus 5.5,
>   `naturalness.v1@f6c6b862`, 3 repeats, seed 20261107). The sheet was drawn from them;
>   no new judging was done before grading.

## Decision rule

Fixed on 2026-12-21, before any grade was read, and coded in `spot_check.py` (`verdict`):

- The judge prefers B on an item when its score (B's share of its repeats, a tie counting
  half) is above 0.5, A when below, and neither at 0.5.
- **Agreement** is counted over the items both the owner and the judge decided (neither
  chose a tie).
- **Lean**: a B rate (ties half) above 55 leans to the rewrite, below 45 to the draft,
  otherwise neither. The owner's B rate is over their choices; the judge's is the mean of
  its item scores.
- **The judge is trusted for en→th as it is** if agreement is at least 75% **and** the
  owner and the judge lean the same way. Otherwise `naturalness.v2` is written against
  what the disagreements show, judged on the same 30 items, and reported against the same
  grades.

**Added on 2026-12-23, after scoring, for the next sheet:** both sides must also have
decided at least half of the items. Without it, a judge that ties almost everything could
pass on one agreed item. v1 (24 of 30) and v2 (20 of 30) both meet it, so it changes no
verdict here.

## Method

1. `spot_check.py sample` drew 15 items per source (seed 20261221) from the items the
   judge compared whose texts differ (pools: 27 statute, 70 general), shuffled the two
   sources together, and put each pair's two texts in a random order. The sheet with text
   stays in the git-ignored `runs/naturalness-judge-check/`; `spot_check_key.json` holds
   ids, which text is B, and the judge's counts.
2. The owner chose the text that reads more like Thai written natively for its genre, or
   a tie, without the key.
3. `spot_check.py tags` labels each pair with the kinds of difference a rule can see
   (`tags.json`, ids and tags only): punctuation only, a different trailing mark, digits,
   Latin words, edit size (under 10%, 10–30%, over 30% of characters), and B over 15%
   longer or shorter.
4. `spot_check.py report` writes `spot_check.json`: agreement overall, per source and per
   tag, and the verdict.
5. After the grades were scored, `spot_check.py rejudge` ran v1 again on the 10
   disagreements for its reasons, then `naturalness.v2` on all 30 items (Opus 5.5, 3
   repeats, the same seed). `report --rejudged rejudge-v2` scored v2 against the same grades.

## Result

**The judge is not trusted for en→th, with either prompt.** `naturalness.v1` agrees with
the owner on 14 of 24 decided items (58%), and `naturalness.v2`, written against the
disagreements, on 12 of 20 (60%). The rule asks for 75% and the same lean. The owner leans
neither way (53.3) and both prompts lean to the rewrite. **`v1` stays the default**: v2 is
kept for the record, but it is not shown to be better.

| | Agreement, decided items | 95% Wilson | Owner's B rate | Judge's B rate | Judge's ties | Trusted |
|---|---|---|---|---|---|---|
| **v1, all 30** | **14/24 (58%)** | 39–76 | 53.3 | 82.8 | 1 | **no** |
| v1, statute | 6/11 (55%) | | 46.7 | 65.6 | 1 | |
| v1, general | 8/13 (62%) | | 60.0 | 100.0 | 0 | |
| **v2, all 30** | **12/20 (60%)** | 39–78 | 53.3 | 72.8 | 5 | **no** |
| v2, statute | 5/9 (56%) | | 46.7 | 60.0 | 3 | |
| v2, general | 7/11 (64%) | | 60.0 | 85.6 | 2 | |

The owner chose the rewrite on 13 items, the draft on 11, and a tie on 6.

- **The judge over-credits the rewrite.** PAR-221 suspected the opposite. In 8 of v1's 10
  disagreements the judge chose the rewrite and the owner the draft. On general text v1
  chose the rewrite on all 15 items, so there it does not tell them apart.
- **What the two weigh differently.** Asked again for its reasons on the 10 disagreements,
  v1 mostly faults general drafts for calques and for mirroring the English, and credits
  restructuring. The owner often preferred those drafts. On statute it weighs standard
  legal formulas, and the owner went the other way in both directions.
- **No rule-visible kind of difference explains it.** Agreement is much the same for small
  (7/12), medium (5/9) and large (2/3) edits. PAR-221's possible bias on a trailing `;`
  could not be tested: only one pair differs in its trailing mark, and the owner tied it.
- **v2 answers "tie" more often but keeps the lean.** It tells the judge that following the
  source is no fault and leaving it no merit. It moved two of v1's 10 disagreements (one to
  the owner's pick, one to a tie), and turned three agreements into ties. It still calls the
  other drafts "heavy" or "translated".
- **v1 is not fully stable.** On the second run, 1 of the 10 items changed from the rewrite
  to a tie.

### What this means for earlier results

- **PAR-233's 88.2 on general en→th is not evidence of a gain by a native reader's
  standard.** The owner's picks on 15 of those items (8 rewrite, 5 draft, 2 ties) are too
  few to show a gain or rule one out.
- **PAR-221's "no gain on en→th statutes" is not contradicted:** the owner's rate on
  statute is 46.7, and the judge's lean would favour the rewrite, not hide a gain.
- **PAR-231's gap to native Thai was not tested here,** because the sheet has no native
  text. A judge that credits distance from the source's wording could inflate that gap, and
  the part the rewrite is said to close.
- **th→en and the other languages are outside this check.**

### Limits

- One grader, who built the pipeline, and 30 items. The intervals are wide and include 75%,
  so this shows that the judge has not earned trust, not how far off it is.
- **v2's figure is in-sample:** its prompt was written after reading the disagreements on
  these items. It was run once and not tuned further. A next version needs a fresh sheet.
- **v2's prompt contradicts itself on additions.** It counts "added emphasis, detail or
  connectors" as a naturalness fault, then says added content does not decide the choice.
  The one disagreement it moved to the owner's pick (item 26) was decided on such an
  addition, which v2 also flagged as a meaning change in all 3 repeats. So that item may
  be a fidelity penalty, not a naturalness gain; without it v2 agrees on 11 of 19 (58%).
  The prompt is left as it was run; a v3 should fix it.
- **Some of the judge's saved reasons are cut short.** `rejudge` stopped reading at the
  first escaped quote, in 4 of v1's 30 reasons and 28 of v2's 90. The raw answers were not
  kept, so the account above of what the judge weighs rests on the complete ones. The
  counts are not affected. `rejudge` now reads the whole reason and keeps the raw answer.
- Some disagreements may be taste: a second native reader would show how far two people
  agree on such pairs, and so what a judge could reach.

**Cost:** $1.19 (v1 on the 10 disagreements $0.30, v2 on all 30 items $0.89).

## Files

| File | What it holds |
| --- | --- |
| [`spot_check.py`](spot_check.py) | Draws the sheet, tags the differences, reports agreement, and re-judges the sheet's items (paid) |
| `spot_check_key.json` | Per sheet number: source, item id, which text is B, the judge's counts. Ids and numbers only. |
| `tags.json` | Per sheet number: the item id and the rule-visible kinds of difference. |
| `spot_check.json` | v1 against the owner: agreement overall, per source and per tag, the verdict, and each item's choice. |
| `rejudge-v1-disagreements.json` | v1's counts on the 10 disagreements, judged again. |
| `rejudge-v2.json`, `spot_check-rejudge-v2.json` | v2's counts on all 30 items, and the same report for them. |
