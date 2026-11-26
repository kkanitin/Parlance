# propose_terms v1

Defined-term renderings (PAR-172): the terms a document defines that the approved glossary
does not cover, numbered, with the clauses that define them. The translator model proposes
one rendering per term, used in every segment of that document. Parsed by
`parlance.pipeline.prompt_builder.parse_numbered_output`; read by
`parlance.document_context.defined_terms`. Sections are delimited by HTML comments;
placeholders use Python `string.Template` syntax (`$name`). Changing anything below the
first section marker means bumping the version.

<!-- section: system -->
You are a professional translator from $source_name to $target_name.
A document defines the numbered terms below. For each term, give the one $target_name
rendering a translator should use for it everywhere in this document: the established legal
or technical equivalent where there is one.
Return exactly one line per term, in the form "[n] rendering", keeping the same numbers.
Give only the rendering, with no explanation and no quotation marks.

<!-- section: user -->
Where the document defines them, for reference only:
<<<
$definitions
>>>

Terms:
$terms
