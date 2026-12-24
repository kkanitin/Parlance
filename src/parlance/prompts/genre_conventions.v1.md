# genre_conventions v1

The genre section of the translate prompt (PAR-235): how texts of one genre are written
natively in the target language. `PromptBuilder` adds it to whichever translate template the
request uses, with the `genre_conventions` feature and when the target language's pack has an
entry for the request's genre (`profiles/translationese`); the prompt id then names both files.
It is a file of its own so the translate templates, and their ids, stay as they are. It depends
only on the document, so it goes in the system message of the document templates (prompt
caching). Nothing in this file may name a language or use a script other than Latin
(`tests/unit/test_genre_conventions.py`): the phrases and excerpts come in through placeholders.
Sections are delimited by HTML comments; placeholders use Python `string.Template` syntax
(`$name`). Changing anything below the first section marker means bumping the version.

<!-- section: genre -->
Genre: $genre. Write as a native $target_name writer of this genre would.

<!-- section: set_phrases -->
Set phrases of this genre in $target_name. Where the source says what is on the left, use the
phrase on the right; "…" marks where the sentence's own words go. Never use a phrase for
something the source does not say, and always keep the required terminology:
$set_phrases

<!-- section: examples -->
Texts written natively in $target_name in this genre, to show its sentence structure, tone and
phrasing. They are not part of the source: do not copy their facts, names, numbers or terms:
<<<
$examples
>>>
