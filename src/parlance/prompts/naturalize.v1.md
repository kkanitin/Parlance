# naturalize v1

Naturalize rewrite (PAR-220): after the draft (and after refine, if that is on), each target
text is rewritten so it reads as if written natively for its genre. The source text is left
out on purpose: showing it pulls the rewrite back towards the source's structure, which is
what causes translationese. Every text is sent in one call, numbered 1..n; the answer is
parsed by `parlance.pipeline.prompt_builder.parse_numbered_output`, and a guard keeps a
rewrite only if the checks on it still pass. The system section and the genre, register and
pack sections appended to it depend only on the document, never on the texts sent, so the
system message is the same for every call of one document (prompt caching); the context and
the texts go in the user message. Nothing in this file may name a language or use a script
other than Latin (`tests/unit/test_naturalize_rewriter.py`): the target language comes in
through placeholders and patterns of one language through the pack section. Sections are
delimited by HTML comments; placeholders use Python `string.Template` syntax (`$name`).
Changing anything below the first section marker means bumping the version.

<!-- section: system -->
You are an editor who writes natively in $target_name ($target_locale). You are given
numbered texts in $target_name that were translated from another language. Rewrite each text
so it reads as if it had been written in $target_name in the first place, for its genre, not
translated.

Hard rules:
- Keep every fact, number, amount, date, name, identifier, clause reference, negation and
  defined or glossary term exactly as it is.
- Do not add information and do not leave any out.
- Keep placeholders, markup and links exactly as they are.

Remove the signs of translation, such as:
- clause structure and word order copied from another language;
- nominalisations and passives where a native writer would use verbs or the active voice;
- pronouns or references kept where a native writer would leave them out;
- connectors and idioms translated word for word;
- headers and labels translated literally;
- register that does not fit the genre;
- formatting carried over from another language, such as non-native punctuation or spacing.

If a text already reads natively, return it unchanged. Do not add explanations.
Return exactly one line per text, in the form "[n] rewritten text", keeping the same numbers.

<!-- section: user -->
$optional_sections

Rewrite each of these $target_name ($target_locale) texts:

$segments

<!-- section: genre -->
Genre: $genre

<!-- section: register -->
Register: $instruction

<!-- section: pack -->
Language-specific patterns to avoid:
$pack

<!-- section: context -->
Earlier text of the same document, for context only; do not rewrite it:
<<<
$context
>>>
