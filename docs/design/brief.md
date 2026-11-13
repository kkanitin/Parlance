# Design brief: Parlance UI revision (PAR-120)

What the redesign had to meet. This file was written for the record from the PAR-120
ticket and the templates in `src/parlance/ui/templates/`. It is not the exact prompt
given to the design tool. The mockups that came out of it are in
[`mockups/`](mockups/), and the tool note is in [README.md](README.md).

## Who uses it

- **Translators** paste Thai or English text, translate it with context
  (glossary, translation memory, register, document context) and check which
  context shaped the output.
- **Reviewers** go through machine translations one segment at a time,
  approve or correct them (which writes to translation memory), and check
  existing translations against the approved glossary.
- **The person running evals** browses finished eval runs to see what each
  piece of context adds. This is often the same engineer who demos the tool.

They use it on a laptop, in the desktop window (`parlance ui`, pywebview with
Edge WebView2) or in a normal browser (`parlance serve`).

## The main task on each page

| Page | Template | Main task |
| --- | --- | --- |
| Home | `home.html` | Pick one of the four tasks below |
| Translate | `translate.html`, `_translation_result.html` | Translate a passage and see the result next to the glossary terms and memory examples used, plus any warning |
| Review | `review.html`, `_review_segment.html`, `_review_summary.html` | Load a sheet, then approve, correct or skip each segment; see progress and a summary at the end |
| Terminology QA | `qa.html`, `_qa_pair.html`, `_qa_batch.html` | Check one pair or a batch file against the glossary; see each term marked found, missing or wrong |
| Eval results | `results.html`, `results_run.html`, `results_items.html`, `results_item.html` | Find a run, read its scores and feature contribution, then drill into items and one item's outputs |
| Errors | `_error.html`, `results_missing.html` | Say what went wrong in plain words, and keep the user's input |

## Must work in Thai

- Thai and English appear side by side on most pages. Thai runs have
  `lang="th"`, a Thai font stack and a line height that leaves room for
  vowels and tone marks above and below the line.
- Thai has no spaces between words. Long Thai segments must wrap inside their
  box, never overflow it, at laptop width and at a narrow window.

## Constraints

- **Functionality unchanged:** same routes, form fields, button labels,
  htmx targets and swaps. The design changes layout, hierarchy, states and
  visual polish only.
- **Stack unchanged (ADR 0009):** Jinja2 templates, htmx and one stylesheet
  (`app.css`). No React, Node build step, Tailwind or CDN. The design is ported
  by hand; generated code is a visual reference.
- **Offline:** the desktop window must work without a network, so fonts and
  scripts are vendored.
- **Every state designed:** empty, loading, error and not-found, as well as the
  filled page.
- **Accessibility basics:** keyboard reachable, visible focus, WCAG AA colour
  contrast, status not told by colour alone, light and dark themes.
- **Data:** only public or sample text goes into the design tool. That means the
  smoke set, `data/public/*` and made-up examples, never customer or private
  documents.
