# ADR 0007: Public test set from OIC's bilingual insurance law, aligned by number

**Status:** accepted · 2026-11-07

## Context
The synthetic smoke set only shows that the pipeline runs. Real numbers need
public Thai↔English insurance text whose licence allows research use and
redistribution in this repository, with both language versions available.
Insurers' English policy wordings are copyrighted and say they are
translations "for information only". The insurance regulator, the Office of
Insurance Commission (OIC, สำนักงาน คปภ.), publishes English translations of
the Insurance Acts and of many of its notifications.

We tried notifications first. Their English translations download directly,
but the Thai originals are behind the OIC law search, which blocks scripted
access. The Royal Gazette copies extract with broken Thai (the nikhahit of
sara am is lost, "ก ากับ"), and a pair we could fetch turned out to be two
different notifications. The Insurance Acts have both versions as directly
downloadable files that extract cleanly.

## Decision
- **Source:** the Life Insurance Act B.E. 2535 as the test document: the Thai
  text from OIC's compilation (ฉบับประมวล) and OIC's English translation.
  Translation memory comes from different documents: the English texts of the
  No. 4 amending Acts (Life and Non-Life), paired with the same sections of
  the Thai compilations. Every file's URL, checksum, split and licence basis
  is recorded in the dataset's `sources.json`.
- **Licence basis:** Thai Copyright Act B.E. 2537, section 7: legislation
  (7(2)) and translations made by a government unit (7(5)) are not copyright
  works.
- **Alignment by numbering, not by sentence similarity.** Laws and
  notifications are numbered ("Section 8" / "มาตรา ๘", "Clause 8" / "ข้อ ๘",
  items "(1)" / "(๑)") and the translation keeps the numbering. A section
  becomes one segment per numbered item when both versions have the same
  items, otherwise one segment. A marker only counts when it continues the
  numbering (a gap of up to two numbers is tolerated), so a cross-reference
  wrapped onto the start of a line is not a new section.
- **Format markers live in `corpus/alignment.py`** (`FORMATS`: `act`,
  `amendment`, `notification`), selected per document in the manifest, not
  in the language profiles. They describe a document genre, not a language,
  and the pipeline never uses them.
- **Extraction by typography.** Only black body text above a size threshold
  is used (per file in the manifest). That drops footnotes, superscript
  footnote markers and the blue links that compilations put between
  sections.
- **Version differences are excluded by rule.** The Thai compilation is
  consolidated to a later amendment than the English translation. Sections
  that amendment changed are listed in the manifest's `exclude_units`, taken
  from the compilation's footnotes. Similarity heuristics would be a guess.
- **Garbled text is dropped, not repaired.** Pairs that fail
  `extraction_problems` or a length-ratio check are dropped and listed in
  `build_report.json`. A wrong reference penalises correct translations.
- **Split by document.** A document goes either to the test set (items in both
  directions) or to translation memory, never both. Memory rows whose
  normalized text occurs in any test source or reference are dropped at build
  time, the same rule the eval leakage guard applies at run time.
- **Native review is tracked per item** (`review_status`: pending, approved,
  fixed; rejected items are removed). Run summaries flag pending items.

## Why
- The Acts are the only Thai↔English insurance source we found whose licence
  clearly allows redistribution and whose two versions we can fetch and
  extract reliably. They are dense in insurance terminology (insured,
  beneficiary, premium, agent, broker, Registrar), which is what the glossary
  feature is meant to help with.
- Number-based alignment is exact for this genre, so reviewers check
  translation quality, not alignment guesses.

## Consequences
- Results on this set describe statute text only. They say nothing about
  customer letters or the `polite_spoken_*` registers. A later version can add
  other sources (the `notification` format is ready once Thai originals are
  available).
- The memory documents amend the same Acts, so their wording recurs in the
  test document. The dataset README reports the measured memory hit rate
  per direction (v0.1: 59.7% en→th, 24.7% th→en at the default settings).
- The English references are an unofficial translation. Native review decides
  whether each one is acceptable as a reference.
- Some publisher pages sit behind bot protection. `parlance dataset download`
  verifies files saved by hand instead of fetching them.
