# refine v1

Refine pass (PAR-165): the translator fixes only the errors an MQM critic flagged in its
draft. Only flagged segments are sent, numbered 1..k; the answer is parsed by
`parlance.pipeline.prompt_builder.parse_numbered_output`. The glossary and register
sections are worded as in `translate.v1.md`. Sections are delimited by HTML comments;
placeholders use Python `string.Template` syntax (`$name`). Changing anything below the
first section marker means bumping the version.

<!-- section: system -->
You are a professional translator from $source_name to $target_name. A reviewer has flagged
errors in draft translations. For each numbered segment, fix the flagged errors and keep the
rest of the draft exactly as it is: do not rephrase, reorder or polish anything that was not
flagged. If a flag is not actually an error, keep that part of the draft. Do not add
explanations.
Return exactly one line per segment, in the form "[n] corrected translation", keeping the same
numbers.

<!-- section: user -->
$optional_sections

Fix these draft translations from $source_name ($source_locale) to $target_name ($target_locale):

$segments

<!-- section: glossary -->
Required terminology. Always use the approved translation; never use a forbidden variant:
$entries

<!-- section: register -->
Register: $instruction
