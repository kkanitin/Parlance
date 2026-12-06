# Grading guide: judge calibration (PAR-205)

Read only this file before grading. The [README](README.md) and `sample.json` show what
the judge said about the sample, so open them after you have graded every row.

The sheet is `runs/20261128T030631Z/judge-calibration-sheet.csv` (UTF-8, git-ignored).
For each row, fill in two columns:

- **`errors`:** every error in the **translation**, separated by `;`. Write each as
  `category/severity`, or `category/severity/translationese`. Write `none` if there
  is none. Example: `accuracy/major; fluency/minor/translationese`.
- **`accept`:** `yes` if you would ship the translation as it is, with no edits; `no`
  if it needs any edit.

`comment` is for your notes. It is not committed.

The categories and severities are the judge's own (`critique.v2`), so a disagreement
means a different judgement, not a different rubric:

| Category | Covers |
|---|---|
| `accuracy` | meaning changed, added or left out; wrong number, date, amount, name or negation |
| `terminology` | a term translated inconsistently or not as the approved glossary says |
| `fluency` | grammar, spelling, punctuation or wording that is wrong in the target language |
| `style` | wrong register or unnatural wording for the document type, meaning intact |
| `locale` | a target-locale convention not followed: number, date, time, currency or address format, punctuation and spacing, or text left in the source language |

`translationese` is a subtype of fluency or style only. It covers wording that follows
the source language instead of reading as if written in the target:

- copied clause structure or word order;
- nominalisations or passives kept where the target would change them;
- pronouns or references the target would leave out;
- connectors or idioms translated word for word;
- literal headers;
- register that doesn't fit the genre.

It is minor unless it makes the text hard to understand.

| Severity | Meaning |
|---|---|
| `critical` | a reader would act wrongly, or the legal or financial meaning changes |
| `major` | the meaning is unclear or partly wrong; a reviewer must fix it |
| `minor` | a small flaw that does not change the meaning |

Give one entry per error. Report errors, not preferences. Judge each row with its
`context_before`.

In Excel, save as **CSV UTF-8**. Google Sheets' CSV download is fine as it is.

When every row has `errors` and `accept`, import the sheet. The
[README](README.md#reproduce) gives the commands.
