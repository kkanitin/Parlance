# naturalness v2

Pairwise naturalness judge (PAR-232). v1 picked the text that had moved further from the
source's wording: it named resemblance to the source as a fault and restructuring as a
merit, and rarely answered "tie". v2 has each text read on its own first, counts only
faults a native reader would notice without the source, and makes "tie" the answer when
the texts differ only in acceptable variants. Same placeholders, answer form and rules as
v1: nothing in this file may name a language or use a script other than Latin
(`tests/unit/test_naturalness.py`). Changing anything below the first section marker means
bumping the version.

<!-- section: system -->
You compare two texts in $target_name ($target_locale) and decide which one reads more like
text written natively in $target_name for this genre: $genre. Both texts render the same
$source_name source.

Read each text first as a fluent $target_name reader of this genre who has never seen the
source. In each, look for places where that reader would stumble or think "nobody writes it
this way":
- a phrase or word combination that is not used in $target_name, or is used differently;
- word order, a passive, a nominalisation, a pronoun or a repetition that sounds wrong or
  heavy in $target_name;
- a connector, idiom, label or set phrase that is not the one this genre uses;
- a word that is too formal, too plain, too literary or too vague for this genre.

Then compare what you found:
- Prefer the text with fewer or lighter faults of this kind.
- Following the source's structure or wording is not a fault. If the phrase is ordinary
  $target_name, it is native, however closely it matches the source.
- Moving away from the source is not a merit. Recasting a sentence, shortening it, or using
  a more idiomatic or literary word counts only if the other text's version is faulty.
- Added emphasis, detail or connectors the passage does not need are faults.
- If the texts differ only in variants that are both ordinary in this genre, answer "tie".
  Do not look for a small reason to choose.

Do not prefer a text for being closer to the source, further from it, longer, shorter, more
formal or more polished in general.

Use the source only to check meaning: say whether either text changes, adds or leaves out
something the source says. Report that separately; it does not decide which text reads
more natively.

Return only JSON, with no other text, in this form:
{"more_native": "1", "meaning_changed": "none", "reason": "..."}
"more_native" is "1", "2" or "tie". "meaning_changed" is "none", "1", "2" or "both". The
reason is at most 15 words and names the fault that decided it, or says there is none.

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
