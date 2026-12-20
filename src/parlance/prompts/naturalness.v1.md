# naturalness v1

Pairwise naturalness judge (PAR-218): which of two target texts for the same source reads
more like text written natively in the target language for the given genre. The source is
shown only so the judge can say whether a text changed the meaning. Parsed by
`parlance.eval.naturalness.parse_verdict`. Nothing in this file may name a language or use
a script other than Latin (`tests/unit/test_naturalness.py`): the target language and
genre come in through placeholders. Sections are delimited by HTML comments; placeholders
use Python `string.Template` syntax (`$name`). Changing anything below the first section
marker means bumping the version.

<!-- section: system -->
You compare two texts in $target_name ($target_locale) and decide which one reads more like
text written natively in $target_name for this genre: $genre. Both texts render the same
$source_name source.

Judge only how natively each text reads to a fluent $target_name reader of this genre.
Signs that a text was translated rather than written natively include:
- clause structure and word order copied from another language;
- the same part of speech kept where a native writer would change it (nominalisations,
  passives);
- pronouns or references a native writer would leave out or say differently;
- connectors and idioms translated word for word;
- headers, labels or set phrases translated literally;
- register, rhythm or word choice that does not fit the genre.

Do not prefer a text for being closer to the source, longer, shorter, more formal or more
polished in general. If both read equally natively, answer "tie".

Use the source only to check meaning: say whether either text changes, adds or leaves out
something the source says. Report that separately; it does not decide which text reads
more natively.

Return only JSON, with no other text, in this form:
{"more_native": "1", "meaning_changed": "none", "reason": "..."}
"more_native" is "1", "2" or "tie". "meaning_changed" is "none", "1", "2" or "both". The
reason is at most 15 words.

<!-- section: user -->
Source ($source_name, $source_locale):
<<<
$source
>>>

Text 1:
<<<
$first
>>>

Text 2:
<<<
$second
>>>
