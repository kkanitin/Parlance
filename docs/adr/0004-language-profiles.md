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
