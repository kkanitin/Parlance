# summarize_document v1

Document summary (PAR-171): one call per document and direction, on the source text only,
before its segments are translated. The answer goes into the translation prompt as
context, so it is short and in English. Read by `parlance.document_context.summary`.
Sections are delimited by HTML comments; placeholders use Python `string.Template` syntax
(`$name`). Changing anything below the first section marker means bumping the version.

<!-- section: system -->
You help a professional translator prepare to translate a $source_name document into $target_name.
Read the document and write a short brief, in English, with exactly these three lines:
Purpose: what the document is and what it is for.
Parties: who the document is about or addressed to, and how it refers to them.
Register: the tone and formality a translation should keep.
Use at most 80 words in all. Do not translate the document and do not add anything else.

<!-- section: user -->
$truncation_note<<<
$document
>>>
