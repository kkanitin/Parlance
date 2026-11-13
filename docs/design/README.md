# UI design (PAR-120)

Mockups for the UI revision in PAR-120. **They are a reference only: the app never
serves them.** The real UI is `src/parlance/ui/`, ported from these mockups by hand
(ADR 0009).

- [brief.md](brief.md): users, the main task on each page, Thai and the other
  constraints.
- [`mockups/`](mockups/): the 12 final mockups as standalone HTML pages, the shared
  reference stylesheet [`mockups/parlance.css`](mockups/parlance.css), and one
  screenshot per page in [`mockups/images/`](mockups/images/).

## Tool: Claude Design

The mockups were drafted in Claude Design. Google Stitch was the other tool the
ticket named, and it was not used. Why Claude Design fitted this job:

- **It ports by hand.** Each mockup is plain HTML with one shared stylesheet
  (`parlance.css`), so the port is a matter of moving markup into the Jinja2
  templates and rules into `app.css`, with no framework code to translate.
- **The boards are editable files.** The review fixes in PAR-122 were applied
  as edits to `parlance.css` and one mockup, on the same canvas, so the
  committed mockups are the reviewed ones.
- **Every mockup has a light/dark switch,** so both themes could be checked
  before porting.

The canvas is <https://claude.ai/artifact/3EYy3mkCYP1wasTJaEETf8> (private to
the project owner). The files here were exported from its signed-off version and
stand on their own.

## What went into the tool

Only public or sample text, as PAR-120 requires. The project owner recorded on
PAR-120 that no customer or private text was used. What the mockups show, and where
it comes from:

| Content | Source |
| --- | --- |
| Eval run figures, the run and item ids, and the item's source, reference and output | The existing screenshots in [`docs/images/ui/`](../images/ui/), which show a run on the public test set `data/public/v0.2` (item `life-act-s05`, from the Thai Life Insurance Act) |
| Glossary terms and their Thai targets (policyholder, premium, sum insured, beneficiary, …) | The synthetic smoke-test glossary `data/glossary.csv` |
| Translate, Review and Terminology QA sentences, QA batch figures, file and reviewer names | Made up for the mockups. "lapse → ขาดอายุ" is not in the glossary |
| Values nobody knows yet (`[chrF]`, `[VERSION]`, `[MAX PAIRS]`, …) | Left as bracketed placeholders |

## Reading the mockups

- Open any page in `mockups/` in a browser. The navigation links between pages
  work. Add `#dark` to the URL for the dark theme.
- Some boards show more than one state on one page (for example
  `translate-states.html`: empty, loading, error and not found). Labels in small
  capitals such as "Empty: before the first translation" name the state and are
  not part of the UI.
- The mockups load IBM Plex Sans, IBM Plex Sans Thai and IBM Plex Mono from Google
  Fonts. The real UI vendors those fonts under `src/parlance/ui/static/vendor/`
  instead (decided in PAR-122), so it works offline.
- Tokens sit on `.pl` in `parlance.css`; in `app.css` they go on `:root`.

| Page | Mockup | Screenshot |
| --- | --- | --- |
| Home | [home.html](mockups/home.html) | [home.png](mockups/images/home.png) |
| Translate, with a result | [translate.html](mockups/translate.html) | [translate.png](mockups/images/translate.png) |
| Translate: empty, loading, error, not found | [translate-states.html](mockups/translate-states.html) | [translate-states.png](mockups/images/translate-states.png) |
| Review: load a sheet | [review.html](mockups/review.html) | [review.png](mockups/images/review.png) |
| Review: one segment | [review-segment.html](mockups/review-segment.html) | [review-segment.png](mockups/images/review-segment.png) |
| Review: finished | [review-finished.html](mockups/review-finished.html) | [review-finished.png](mockups/images/review-finished.png) |
| Terminology QA: one pair | [qa.html](mockups/qa.html) | [qa.png](mockups/images/qa.png) |
| Terminology QA: batch result | [qa-batch.html](mockups/qa-batch.html) | [qa-batch.png](mockups/images/qa-batch.png) |
| Eval results: runs | [results.html](mockups/results.html) | [results.png](mockups/images/results.png) |
| Eval results: one run | [results-run.html](mockups/results-run.html) | [results-run.png](mockups/images/results-run.png) |
| Eval results: items | [results-items.html](mockups/results-items.html) | [results-items.png](mockups/images/results-items.png) |
| Eval results: one item | [results-item.html](mockups/results-item.html) | [results-item.png](mockups/images/results-item.png) |

![Translate mockup: source form on the left, translation and the context used on the right](mockups/images/translate.png)

## Review

The mockups were checked before porting (PAR-122) in light and dark, at 1280 px
and 390 px:

- Thai renders and wraps inside its boxes.
- No page scrolls sideways.
- All text/background colour pairs pass WCAG AA.

The fixes from that review are already in these files.

## After the port

[verification.md](verification.md) records how the redesign was checked against the
pre-redesign UI (PAR-129): the before/after diff, Thai, widths, contrast, keyboard and
offline.
