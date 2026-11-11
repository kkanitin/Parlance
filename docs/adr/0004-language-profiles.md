# ADR 0004 — Languages as plug-in profiles

**Status:** accepted · 2026-11-06

## Context
Thai and English differ in ways that touch every stage. Thai has no spaces
between words, uses a space to end a sentence, has polite particles (ครับ/ค่ะ)
and dates documents in the Buddhist Era. English inflects plurals and needs
word boundaries. More language pairs come later.

## Decision
Each language implements the `LanguageProfile` protocol
(`src/parlance/profiles/base.py`): `split_sentences`, `tokenize`, `normalize`,
`term_pattern`, `register_options`, `format_date`, plus `default_locale`,
`default_register` and `sentence_separator`. The registry is the only place a
language code is resolved. The pipeline, matcher, checker and prompt builder
never contain `if lang == ...`.

## Why
- Adding a language means one new module and its tests; core code is untouched.
- Language rules are tested where they live. For example, Thai terms are
  matched on normalized text, not tokens, because `newmm` keeps "ตามเงื่อนไข"
  as one token and would hide the glossary term "เงื่อนไข".
- Register is data (an id plus the prompt instruction), so test sets and API
  callers can name it, and it is validated against the target profile.

## Consequences
- The protocol will grow as languages arrive (e.g. script conversion). Adding a
  method means implementing it in every profile; that is intended.
- Engines are pinned (`crfcut`, `newmm`) so an upstream default change cannot
  silently change segmentation.

## Validation: Japanese and Vietnamese (PAR-47, 2026-11-10)
Two languages were added to test the decision: `profiles/ja.py` and
`profiles/vi.py`, each one module plus its tests and a line in the registry.
The `LanguageProfile` protocol did not change.

**Language behaviour stayed inside the profiles.** Japanese needs NFKC,
bracket-aware sentence splitting, no sentence separator, spelling variants
(填補/てん補) and era dates. Vietnamese needs whole-syllable matching and one
tone-mark placement (hoà = hòa). Both fit the existing methods.

**Core changes that were needed (none of them is `if lang == ...`):**
- `pipeline/term_checker.py`: the post-check now ignores a target term inside a
  longer glossary target term (保険者 inside 被保険者). Thai and English never had
  such pairs in the glossary, so the existing v0.2 results did not change. Callers pass
  `glossary=` (PAR-72).
- `corpus/`: two new source formats, because neither public source is a pair of
  PDFs numbered like Thai law. `jlt` reads a file with the two languages on
  alternating lines (`interleaved.py`, PAR-73), and `fleurs` joins one file per
  language on a sentence id (`sentence_pairs.py`, PAR-112). Each manifest also
  states its review level (`review`), and `eval/dataset_reviews.py` shows it with
  every result.
- `tests/unit/test_public_dataset.py` reads the domain from the manifest instead
  of assuming `insurance`.

**Found, not fixed (core still assumes Thai/English or a Latin `[n]`):**
- `parse_numbered_output` accepts only ASCII `[n]` (not full-width `［１］`) and
  joins wrapped lines with a space, which is wrong for Japanese.
- The UI's language pairs (`ui/common.py: PAIRS`), the CLI's `--to th` default and
  the FLEURS speech sample (`eval/speech_sample.py`) are fixed to Thai/English.
- `corpus/alignment.py` (`FORMATS`, `_DIGITS`) knows Thai and English numbering
  only. The new formats go around it rather than extending it.
- The fuzzy pass of the glossary matcher ignores tone marks: "phi bảo hiểm" scores
  about 91.7 against "phí bảo hiểm", just under the 92 threshold.
- Defaults assume insurance: `domain="insurance"` in the CLI, UI and memory
  commands, and the LLM judge prompt (`prompts/judge.v1.md`).
