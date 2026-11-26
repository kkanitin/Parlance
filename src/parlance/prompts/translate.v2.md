# translate v2

Document-level context (PAR-173). Same sections as v1 plus `summary`, `defined_terms` and
`window`, in a new order: the part that is the same for every segment of a document
(instructions, domain, register, summary, defined terms) is in the system message, first,
so a provider's prompt cache can reuse it (ADR 0008); the per-item part (glossary
matches, memory, neighbouring text, segments) is in the user message. Used only when a
document-context feature is on; `translate.v1` stays for every other request. Sections
are delimited by HTML comments; placeholders use Python `string.Template` syntax
(`$name`). Changing anything below the first section marker means bumping the version.

<!-- section: system -->
You are a professional translator from $source_name to $target_name.
Translate each numbered segment faithfully and completely. Do not add explanations.
Return exactly one line per segment, in the form "[n] translation", keeping the same numbers.

$document_sections

<!-- section: user -->
$item_sections

Translate these segments from $source_name ($source_locale) to $target_name ($target_locale):

$segments

<!-- section: domain -->
Domain: $domain. The text comes from $domain documents; keep legal and contractual meaning exact.

<!-- section: register -->
Register: $instruction

<!-- section: summary -->
About the document these segments come from (for context; do not translate it):
<<<
$summary
>>>

<!-- section: defined_terms -->
Terms this document defines. Translate each one the same way every time it appears:
$entries

<!-- section: glossary -->
Required terminology. Always use the approved translation; never use a forbidden variant:
$entries

<!-- section: memory -->
Approved translations of similar segments. Follow their wording where it fits:
$examples

<!-- section: context -->
Preceding text from the same document, for reference only (do not translate it):
<<<
$context
>>>

<!-- section: window -->
Neighbouring text from the same document, for reference only (do not translate it):
$window
