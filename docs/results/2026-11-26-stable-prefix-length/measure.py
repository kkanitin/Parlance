"""Measure translate.v2's stable per-document prefix on the public test sets (PAR-175).

Offline: no model call. The prefix is the v2 system message (instructions, domain,
register, summary, defined terms), which is the same for every item of one document and
direction, so it is the part a provider's prompt cache could reuse (ADR 0008).

- **Summary**: an upper bound. The real brief is capped at `SUMMARY_MAX_CHARS` (800)
  characters of English; a placeholder of exactly that length is used.
- **Defined terms**: the terms the source profile finds in the whole document, rendered
  with the glossary where it has them and otherwise with the term the *other* direction's
  profile finds at the same position (both directions define the same terms in the same
  order), a realistic stand-in for a proposal.
- **Tokens**: litellm's `token_counter`, which for Claude models falls back to a tiktoken
  encoding, not Claude's own tokenizer. Claude's tokenizer can need up to about 1.35x as
  many tokens, so both the count and count x 1.35 are reported.

Run from the repository root:
``uv run python docs/results/2026-11-26-stable-prefix-length/measure.py``
"""

import json
from pathlib import Path

import litellm

from parlance.config import PACKAGED_PROMPTS, PROJECT_ROOT
from parlance.document_context.summary import SUMMARY_MAX_CHARS
from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.models import DefinedTerm, Segment
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.profiles import get_profile, resolve_register

MODEL = "anthropic/claude-sonnet-5-5"
MINIMUM = 512  # tokens: Sonnet 5.5, Haiku 5.5 and Opus 5.5 (Anthropic prompt caching docs)
TOKENIZER_MARGIN = 1.35
SETS = {"oic-insurance-acts@0.2": "v0.2", "jlt-insurance-acts@0.1": "ja-v0.1"}
# English legal prose at the cap: "x" * 800 would tokenize far more compactly than a brief.
_BRIEF = (
    "Purpose: an act that licenses and supervises life insurance companies, agents and "
    "brokers. Parties: the Registrar, the Insurance Commission, licensed companies and "
    "policyholders. Register: formal statutory English with defined terms. "
)
SUMMARY = (_BRIEF * (SUMMARY_MAX_CHARS // len(_BRIEF) + 1))[:SUMMARY_MAX_CHARS]


def _items(folder: str) -> list[dict[str, str]]:
    path = PROJECT_ROOT / "data" / "public" / folder / "test_set.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _built(folder: str) -> list[tuple[str, list[DefinedTerm], str]]:
    """(direction, defined terms, v2 system message) per direction, in sorted order."""
    items = _items(folder)
    glossary = read_glossary_csv(PROJECT_ROOT / "data" / "public" / folder / "glossary.csv")
    glossary = glossary + reverse_terms(glossary)
    builder = PromptBuilder(PACKAGED_PROMPTS)
    pairs = sorted({(i["source_lang"], i["target_lang"]) for i in items})
    rows: list[tuple[str, list[DefinedTerm], str]] = []
    for source_lang, target_lang in pairs:
        source, target = get_profile(source_lang), get_profile(target_lang)
        doc = " ".join(i["source"] for i in items if i["source_lang"] == source_lang)
        other = " ".join(i["source"] for i in items if i["source_lang"] == target_lang)
        found = source.find_definitions(doc)
        stand_in = target.find_definitions(other)
        approved = {
            source.normalize(t.source_term): t.target_term
            for t in glossary
            if t.source_lang == source_lang and t.target_lang == target_lang
        }
        terms = [
            DefinedTerm(
                source_term=term,
                target_term=approved.get(source.normalize(term))
                or (stand_in[n] if n < len(stand_in) else term),
                origin="glossary" if source.normalize(term) in approved else "proposed",
            )
            for n, term in enumerate(found)
        ]
        domain = items[0]["domain"]
        register = resolve_register(target, None)
        prompt = builder.build(
            [Segment(text="x", index=0)],
            source,
            target,
            target.default_locale,
            target.default_locale,
            domain=domain,
            register=register,
            register_domain=domain,
            document_template=True,
            summary=SUMMARY,
            defined_terms=terms,
        )
        rows.append((f"{source_lang}-{target_lang}", terms, prompt.system))
    return rows


def prefixes(folder: str) -> list[str]:
    """Each direction's stable prefix (the v2 system message), as `_measure` orders them."""
    return [system for _, _, system in _built(folder)]


def _measure(folder: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for direction, terms, system in _built(folder):
        counted = litellm.token_counter(model=MODEL, text=system)
        rows.append(
            {
                "direction": direction,
                "defined_terms": len(terms),
                "from_glossary": sum(t.origin == "glossary" for t in terms),
                "prefix_chars": len(system),
                "prefix_tokens": counted,
                "prefix_tokens_upper": round(counted * TOKENIZER_MARGIN),
            }
        )
    return rows


def main() -> None:
    out = Path(__file__).with_name("prefix_lengths.json")
    result = {
        "template": PromptBuilder(PACKAGED_PROMPTS).document_template.template_id,
        "token_counter": f"litellm.token_counter({MODEL!r}) (tiktoken fallback)",
        "tokenizer_margin": TOKENIZER_MARGIN,
        "summary_chars": len(SUMMARY),
        "cache_minimum_tokens": MINIMUM,
        "sets": {name: _measure(folder) for name, folder in SETS.items()},
    }
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
