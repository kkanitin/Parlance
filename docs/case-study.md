# Case study: context-aware translation for Thai insurance documents

How Parlance went from an ambiguous problem ("our translations are inconsistent")
to a measured answer ("translation memory and the glossary help; the rest does
not, and here is what each costs"). Every number below is quoted from a committed
run under [`results/`](results/) and links to it. Next to each score is the review
status of the test set it was measured on:

- **oic v0.2** (`oic-insurance-acts`, Thai insurance law): references
  **reviewed by two LLM reviewers (Cohen's κ 0.76), not by a native speaker**.
  A native spot-check is PAR-42.
- **th-fleurs v0.1** (`fleurs-th-en`, general-domain Thai): **unreviewed**.

Read every score as "against these references", not as human-judged quality.

## Customer problem

The customer is an insurer, or the translation team serving one, that publishes
Thai↔English documents in a regulated market: policy wording, claims letters,
notices, the statutes they cite. No client data was used; the test documents are
public Thai insurance acts. General machine translation fails them in three ways:

- **Wrong term.** "Policy" becomes นโยบาย (government policy) instead of
  กรมธรรม์ (insurance policy). In a contract, a wrong term changes what is covered.
- **Inconsistent terms.** One concept is translated three ways in one document, so
  a reader cannot tell whether three clauses mean the same thing.
- **Wrong register.** A claims letter comes out in the register of a statute, or
  the reverse.

The people hurt are the policyholder who reads the Thai version and misunderstands
their cover, the insurer that answers to the regulator and to disputes over
wording, and the reviewers who spend their time fixing the same terms by hand.

## Discovery and scoping

The request sounded like "build a better translator". The question underneath was
"which context actually fixes these errors, and is it worth its cost?" So the
first thing built was not a feature but a way to answer that:

1. **A pipeline with modes that switch context on one piece at a time**: `plain`
   (no context), `glossary` (approved terms), `full` (glossary, translation
   memory, register, document context, domain wording), plus Google Translate as
   an external baseline.
2. **A public test set** from Thai insurance law with labelled expected terms
   ([ADR 0007](adr/0007-public-test-set-from-oic-insurance-law.md)), because a
   claim about terminology needs items where the right term is known.
3. **Paired significance tests** on every difference
   ([ADR 0006](adr/0006-paired-significance-for-eval.md)), so a 0.5 chrF wobble
   is not reported as a win.

What was explicitly **not** built:

- **No LangChain or LlamaIndex** ([ADR 0003](adr/0003-no-langchain.md)). The
  pipeline is linear, and the project's value is showing exactly what context
  went into each prompt. A framework would hide that. LiteLLM alone gives provider
  portability.
- **No prompt caching** ([ADR 0008](adr/0008-no-prompt-caching-for-per-segment-prompts.md)).
  Measured first: the stable prompt prefix is about 110 tokens, under the
  512-token cache minimum, and padding it would cost more than it saves. The cost
  lever that matters is the model choice (below).

## Approach

Context injection: give the model what a professional translator uses (approved
glossary, translation memory of approved past translations, surrounding text,
target register) and nothing else changes. All LLM modes share **one prompt
template** with optional sections
([ADR 0005](adr/0005-one-prompt-template-for-all-modes.md)), so the only
difference between two modes is the feature under test, and the template's
content hash is recorded in every run. Terms are checked after translation in
every mode, so modes compare directly. Leave-one-out modes (`full-minus-memory`,
`full-minus-glossary`, …) measure each feature's contribution.

## Measured outcome

All runs on Claude Sonnet 5.5, temperature 0, 311 items per direction.

**Score and cost per mode** (oic v0.2, LLM-reviewed; 95% bootstrap intervals;
[run](results/2026-11-10-domain-oic-v0.2/summary.md)):

| Pair | Mode | chrF | Term acc. | Cost / 1k items |
|---|---|---|---|---|
| en→th | plain | 74.6 [73.5, 75.7] | 92% [89%, 94%] | USD 2.47 |
| en→th | full | 78.6 [77.5, 79.6] | 100% [100%, 100%] | USD 3.99 |
| th→en | plain | 67.2 [66.3, 68.1] | 83% [79%, 87%] | USD 1.66 |
| th→en | full | 68.1 [67.1, 69.0] | 100% [99%, 100%] | USD 2.50 |

Google Translate scores 62.7 chrF and 80% term accuracy en→th: Δ chrF −10.6
[−11.8, −9.4] against `glossary` (oic v0.2, LLM-reviewed;
[baseline run](results/2026-11-07-baseline-oic-v0.2/summary.md)).

**Which context feature helps** (`full` minus `full` without the feature; oic
v0.2, LLM-reviewed; [ablation run](results/2026-11-08-ablation-oic-v0.2/summary.md)):

- **Translation memory brings the en→th quality gain:** +3.6 chrF [+3.0, +4.4].
  In th→en it adds +0.2 [−0.2, +0.7], not significant; only 25% of th→en items
  find a memory match, against 59% en→th.
- **The glossary brings terminology:** +7 pp term accuracy [+5, +10] en→th and
  +13 pp [+10, +17] th→en.
- **Domain wording, register and document context show no measurable effect**:
  every interval includes zero. They cost tokens and could be dropped.

**What the insurance domain adds over no domain** (`full` minus `full-no-domain`;
oic v0.2, LLM-reviewed; [run](results/2026-11-10-domain-oic-v0.2/summary.md)):
+3.3 chrF [+2.6, +4.0] and +7 pp terms [+5, +10] en→th; +1.0 chrF [+0.4, +1.5]
and +16 pp [+13, +19] th→en. On general Thai text with no domain data, Parlance
works as a plain translator: 57.7 chrF [55.1, 60.1] en→th and 66.2 [63.5, 69.0]
th→en (th-fleurs v0.1, **unreviewed**, 150-item subset;
[run](results/2026-11-10-general-fleurs-th-v0.1/summary.md)). The two sets are
different texts, so those absolute scores do not measure a domain penalty.

**The loop gets better with use.** Writing reviewed translations of half a
document back into memory lifts chrF on the other half by +1.6 [+0.8, +2.4]
en→th and +1.4 [+0.7, +2.2] th→en (oic v0.2, LLM-reviewed;
[write-back run](results/2026-11-08-write-back-oic-v0.2/summary.md)).

## Tradeoffs and decisions

- **Local vs cloud model.** `qwen3:8b` on one desktop GPU keeps data on-premises
  but trails Sonnet 5.5 in `full` mode by Δ chrF −17.0 [−18.3, −15.8] en→th
  and −6.5 [−7.4, −5.7] th→en. The glossary closes the terminology gap (en→th
  term accuracy 47% in `plain` → 97% with the glossary, 98% in `full`) but not
  the rest (oic v0.2, LLM-reviewed;
  [run](results/2026-11-08-local-vs-cloud-oic-v0.2/summary.md)). For a customer
  that cannot send text to a cloud API, this is the price; the
  [local model guide](local-llm.md) shows how to run it.
- **Haiku vs Sonnet.** Haiku 5.5 in `full` mode costs USD 0.26 per 1,000 items
  en→th against USD 4.03 for Sonnet (USD 0.13 vs 2.51 th→en), for −3.3 chrF
  [−4.0, −2.6] en→th and −0.8 [−1.5, −0.1] th→en (oic v0.2, LLM-reviewed;
  [run](results/2026-11-08-haiku-vs-sonnet-oic-v0.2/summary.md)). For
  a high-volume, reviewed workflow, Haiku with full context is the default to
  propose; Sonnet for documents that ship without review.
- **Needs-review flagging: how much reviewer time it saves.** Honestly, not much
  yet. Without the LLM judge, the default threshold flags 99% of items (safe,
  saves nothing). With the judge (Haiku 5.5, USD 0.17 for 622 items), reviewing
  the lowest-scored 24% of items catches 32% of the bad ones, only a little better
  than a random 24% (oic v0.2, LLM-reviewed; "bad" means far from an LLM-reviewed
  reference; [flagging run](results/2026-11-10-flagging-oic-v0.2/flagging.md),
  [write-up](results.md#needs-review-flagging-can-a-reviewer-skip-most-segments)).
  The target of reviewing ~20% at useful recall is not met, and the docs say so.
  What flags do give today is a reason per segment (a glossary term not used,
  lost numbering, added text).

## Limits and next steps

- **No test set is native-reviewed.** oic v0.2 references were checked by LLMs;
  th-fleurs v0.1 is unreviewed. A native spot-check (PAR-42) is the first thing to
  do before quoting these numbers to a customer as quality.
- **Insurance is the only domain with data.** A new customer domain needs a
  glossary, approved translations and an eval set; the
  [new-domain playbook](playbook-new-domain.md) walks through intake, baseline,
  ablation and a go/no-go on a toy domain.
- **One customer at a time.** Glossary and memory are not separated per client,
  and there is no auth or usage metering. A multi-tenant API (PAR-76) is needed
  before a second customer, not before the first.
- **Flagging needs better signals**: a stronger or ensemble judge, semantic
  embeddings for memory, and native-reviewed error labels to measure the flag
  directly.

## Short version (CV / LinkedIn)

**Parlance: context-aware Thai↔English translation with a measured eval harness.**
Built a translation pipeline for regulated insurance documents that injects an
approved glossary, translation memory, register and document context into an LLM
prompt, then measures whether each piece helps. One prompt template for every
mode and paired bootstrap and randomization tests with Holm correction make each
difference attributable. On public Thai insurance law (LLM-reviewed
references), the insurance context raised chrF by +3.3 and term accuracy by
+7 points en→th over the same model with no domain; an ablation showed
translation memory drives quality, the glossary drives terminology, and three
other features have no measurable effect.
Quantified tradeoffs for customers: a local 8B model trails by 17 chrF, and
Haiku with full context cuts cost 15–20× for −0.8 to −3.3 chrF. Reported where it fell
short: review flagging does not yet save reviewer time. Python, LiteLLM, Postgres
and pgvector, FastAPI, htmx.
