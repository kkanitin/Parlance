# Verifying the redesign (PAR-129)

The PAR-120 redesign was meant to change how the UI looks and nothing else. This page
records how that was checked on 2026-11-13, on the epic branch after the four page ports
(PAR-124 to PAR-128).

**Baseline:** the templates at `6da4f6c`, the commit before the first redesign commit
(`77ff107`). **After:** the templates on the epic branch.

## 1. Same behaviour, before and after

**Method.** Every UI route renders through the one `templates` object in
`src/parlance/ui/common.py`, and the views in `ui/*.py` did not change (see below). So both
versions ran in one process. The Jinja loader pointed first at the baseline templates
(exported with `git archive`), then at the current ones. Each run got fresh in-memory
fakes:

- the glossary from `data/glossary.csv`
- an in-memory translation memory
- the stub model from `tests/fakes.py`
- the eval runs in `docs/results/` and `runs/`

Each run walked the same 40 requests. For every response, a parser collected what the
browser, htmx and a screen reader act on:

- forms and their `method`, `action`, `enctype` and every `hx-*` attribute
- each field's `name`, `type`, `required` and `accept`
- hidden values, and select options with which one is selected
- link targets, swap-target ids, `lang`, `aria-live` and `role`
- the visible words
- status codes, `content-type` and `content-disposition`, and the bytes of the CSV
  report

Then it diffed the two runs.

| Flow | Requests | Result |
| --- | --- | --- |
| Translate | each mode (`plain`, `glossary`, `full`, `google`) in both directions, no domain, a long Thai paragraph, empty text (422), a model error (502). `google` is 503 in both runs: no key is configured | Same status codes. The result fragment has the same contract and the same words |
| Review | load a sheet; approve; correct; an empty correction (422, stays on the segment); skip to the finished summary; an unreadable sheet (422) | Same status codes, hidden fields, `#review-area` swaps and words |
| Terminology QA | one pair in each direction; a pair with no glossary terms; an empty target (422); a batch file; a batch with nothing to fix; the CSV report; an unreadable file (422); the glossary unavailable (503) | Same status codes and words. The CSV report is byte for byte the same, and so is its filename |
| Eval results | the runs list; a committed run and a local run; items, filtered by direction and paged; an item from each run; a missing run and a missing item (404) | Same status codes, links, query parameters and words |

Every difference the diff found was intended:

- **Translate:** the form's `hx-indicator` also names `#result-loading`, the new
  loading panel that hides the previous result while a translation runs (PAR-125). The
  page has a new empty-state text.
- **Review and QA:** the file help text has an id that its file input references with
  `aria-describedby`. The Review help moved into an aside headed "What the sheet
  needs".
- **Every page:** the brand mark gained a Thai `ก` in a `lang="th"` span.
- **Eval results:** the wide tables sit in `role="region"` boxes with `tabindex="0"` and
  a label, so they can be scrolled from the keyboard (added in this sub-task).
- **Separators:** the `·` between values is gone where values became chips or pills.
- **Item page, failed output:** a failed output no longer shows its expected-term
  counts, which are all zero or missing for a failure. The mockup leaves them out too.
  This is the one place where the page now shows less. No committed run has a failed
  item, so the diff above didn't exercise it; the unit tests do.

The diff caught one unintended loss: the "Expected terms:" label in front of the term
counts on the item page. It's back.

**Backend.** `git diff main -- src/parlance/ui/*.py src/parlance/api` changes one line:
`ui/common.py` registers the `font/woff2` type so the vendored fonts are served correctly
(PAR-124). Nothing else in the views, routes or API changed.

**Tests.** All 111 UI tests (`tests/unit/test_ui*.py`) pass. These changed because they
matched markup that was purely presentational:

| Test | Was | Now |
| --- | --- | --- |
| `test_ui_translate.py`, the result metadata | one line `en-GB->th-TH · full · fake/echo` | one chip per value |
| `test_ui_review.py`, the finished summary (two tests) | table rows `<th>Approved</th><td>1</td>` | stat tiles `<b>1</b>Approved` |
| `test_ui_qa.py`, the batch summary | table rows, and the summary text `bad · en-GB->th-TH · 1 wrong term` | stat tiles, and a chip and a pill in the summary. It still checks the same figures |

`test_ui.py` only gained tests: the vendored font is served, and the stylesheet loads
nothing from the network.

## 2. Thai rendering

- `test_ui_thai_and_logs.py` passes: `lang="th"`, the Thai font stack, and no
  `word-break: break-all` or `overflow-wrap: anywhere`. It caught one such rule during
  the port, which was removed.
- **Long Thai.** A Thai paragraph of about 500 characters with no spaces went into each
  place Thai appears: the translate result, a QA pair, a QA batch pair and a review
  segment. It also checked an eval item from `data/public/v0.2`. No text box, panel,
  chip or pill overflowed, at 1280, 1366, 600 and 390 px wide.
- **Line breaks.** Thai wraps where the browser's ICU dictionary finds word boundaries.
  ICU sometimes misreads a compound: it splits ตามพระราชบัญญัติ into
  `ตามพ|ระ|ราช|บัญญัติ` (checked with `Intl.Segmenter`), so a line can end in the middle
  of that phrase. That comes from the browser and is the same in the old UI. No CSS
  rule forces breaks inside words.

## 3. Laptop width and narrow windows

All nine pages and the four submitted flows above were loaded in fixed-width frames at
1280, 1366, 600 and 390 px: 52 checks.

- **No page scrolls sideways at any width.**
- At 1280 and 1366 px, no table needs to scroll. The runs list let Model and Test set
  wrap so its Review column fits.
- At 600 and 390 px, only the wide eval tables scroll, inside their own boxes: the runs
  list, the run's score and contribution tables, and the items table. This is as
  designed.

## 4. Accessibility

**Contrast.** Computed from the `app.css` tokens for every colour pair the UI uses, in
both themes:

- **Text, 4.5:1:** body, muted and link text on the page, panel and sunken backgrounds;
  button text; each status pill; marks and notes; the red "missing" text. Every pair
  passes. The lowest are 5.58 in light (muted on sunken) and 6.42 in dark.
- **Non-text, 3:1:** the focus outline on each background, field borders, and the
  wrong-term and missing underlines and borders. In light, the strong border on the
  sunken file input was 2.72. `--border-strong` in light changed from `#8a93a3` to
  `#7d8696`, which gives 3.67 on panels and 3.22 on sunken areas. The mockup
  stylesheet keeps the old value; `app.css` is the source of truth now.
- **Light theme, visually:** checked on the Terminology QA result and an eval item, with
  the dark-theme rule removed in the page.

**Keyboard.** Tab was pressed through five pages: Translate with a result, a Review
segment, Terminology QA with a batch result, an eval run, and the eval items list. Every
control was reachable in reading order with a visible 3 px focus ring:

- the nav and back links
- textareas, selects and the file input
- Translate and Copy
- Approve as-is, Save correction and Skip
- Check, Check file and Download
- each "Pairs to fix" `<summary>`
- each eval table region, the item links, and the direction filter

The pager links are plain links after the item links.

No element has a negative `tabindex`.

## 5. Offline

On all eight pages, the browser's resource list had only same-origin entries (htmx,
`app.js`, `app.css` and the vendored IBM Plex fonts), and the fonts loaded.
`test_stylesheet_loads_only_vendored_fonts` keeps it that way.

## 6. Where it was checked

- **A normal browser:** Chrome, against `127.0.0.1` with the fakes above.
- **The pywebview desktop window:** see the PAR-129 comment in Jira for who checked it
  and when.
