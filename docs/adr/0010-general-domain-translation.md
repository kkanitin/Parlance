# ADR 0010: Any domain, with insurance as the best-supported one

**Status:** accepted · 2026-11-10

## Context
Parlance started as a Thai↔English insurance pipeline, and insurance was
hard-wired into it. Every profile's default register told the model to write
"as in insurance policy wording". `"insurance"` was the default domain in about
eight places, and nothing could say "no particular domain". The UI described
the app as insurance-only. Yet users have documents from other domains, and the
Vietnamese set (`vi-v0.1`) was already general text. Lower accuracy outside
insurance is acceptable, but it should be measured, not guessed (PAR-105).

## Decision
- **A domain is a plain name** that selects glossary terms, translation memory
  entries and, optionally, register wording by exact match
  (`src/parlance/domains.py`). A name with no data works: it finds no terms
  or memory.
- **No domain is `None`.** Callers say it with an explicit `null` or an empty
  string (API, CLI `--domain ""`, UI "No domain"). It has no domain section, no
  glossary or memory lookup, and neutral register wording. **`general` is not
  reserved.** It is an ordinary domain name that a general-purpose glossary can
  use, as `vi-v0.1` and `th-fleurs-v0.1` do. We chose `None` over a reserved
  word so that there is one way to say "no domain", and so that a domain called
  `general` can have data of its own.
- **The default stays `insurance`** (`DEFAULT_DOMAIN`). A request that leaves the
  domain out behaves exactly as before, so existing scripts, API clients and
  eval runs keep their results. Saving a review to translation memory still
  needs a domain.
- **Register wording is per domain.** Each register's `prompt_instruction` is
  neutral ("Use formal written Thai (ภาษาเขียนทางการ)."). A domain that needs
  its own wording gives the complete replacement text in `domain_instructions`;
  insurance keeps its old text. The wording follows the request's domain even
  when the domain feature is off. Insurance prompts are therefore byte for byte
  the same as before, `full-minus-domain` included, and a snapshot test pins
  them (`tests/unit/test_prompt_snapshots.py`).
- **The prompt template is unchanged.** Its domain section still says "keep
  legal and contractual meaning exact". That suits insurance but is odd for, say,
  a travel domain. Changing it would change every insurance prompt and the
  template id `translate.v1@8efe4b52`, so it is left for a later template
  version.
- **Measure it.** `eval --no-domain MODES` runs a mode again with no domain and
  reports the paired difference. Eval summaries also give each mode's absolute
  score with a bootstrap interval.

## Results
PAR-109 ran Claude Sonnet 5.5 on 2026-11-10. Details are in the README section
[General domain vs insurance](../../README.md#general-domain-vs-insurance) and
in `docs/results/2026-11-10-general-fleurs-th-v0.1/` and
`docs/results/2026-11-10-domain-oic-v0.2/`.

- **General Thai text with no domain** (`th-fleurs-v0.1`, M subset, unreviewed):
  57.7 chrF [55.1, 60.1] en→th and 66.2 [63.5, 69.0] th→en, with no errors.
- **What the insurance domain is worth on insurance text** (`v0.2`, LLM-reviewed,
  `full` minus `full-no-domain`, paired over 311 items per direction):
  - en→th: +3.3 chrF [+2.6, +4.0] and +7 pp term accuracy
  - th→en: +1.0 chrF [+0.4, +1.5] and +16 pp term accuracy
- **With no domain, insurance text scores like `plain`.** The accuracy a user
  gives up outside insurance is the context's gain, not a penalty for leaving
  the domain.

The two sets are different texts, so their absolute chrF is not a like-for-like
domain comparison.

## Consequences
- **Adding a domain** needs no code. Import a glossary and translation memory
  whose `domain` column has the new name (`parlance glossary import`,
  `parlance memory import`); the UI picker then lists it, because it reads the
  domains from the data. Optionally, add
  `domain_instructions={"<name>": "<complete instruction>"}` to the register
  options of each target profile. Without it the neutral wording is used.
- **Register text lives in the profiles, not the template.** Changing it does not
  change the template id. Neutralising the default registers changed the
  prompts for `vi-v0.1` (domain `general`) and for any non-insurance domain under
  the same `translate.v1@8efe4b52`. Compare runs from before and after 2026-11-10
  on those sets with that in mind; insurance runs are unaffected.
- **Callers that relied on a blank domain meaning insurance now get no domain.**
  This affects the UI forms, which FastAPI turned into the default. The UI now
  always sends the picked domain. API callers that omit the field still get
  insurance.
- The repositories gained `domains()` (Postgres `SELECT DISTINCT`), and
  terminology QA reports a `note` when there is no glossary to check against.
