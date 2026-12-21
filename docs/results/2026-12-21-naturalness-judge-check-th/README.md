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

## Result

Pending the owner's grades.

## Files

| File | What it holds |
| --- | --- |
| [`spot_check.py`](spot_check.py) | Draws the sheet, tags the differences, reports agreement, and re-judges the sheet's items (paid) |
| `spot_check_key.json` | Per sheet number: source, item id, which text is B, the judge's counts. Ids and numbers only. |
| `tags.json` | Per sheet number: the rule-visible kinds of difference. |
