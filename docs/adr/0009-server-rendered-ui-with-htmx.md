# ADR 0009 — Server-rendered UI with Jinja2 and htmx, in a pywebview window

**Status:** accepted · 2026-11-08

## Context
The desktop UI epic (PAR-97) adds translate, review, terminology QA and eval
results pages for translators and reviewers. Parlance is not deployed, so the
UI runs locally: `parlance ui` starts the FastAPI app on localhost and opens it
in a native window (`pywebview`, Edge WebView2 on Windows). The same pages must
also work in a normal browser. The epic requires the UI to be built on the
public API with no backend logic of its own, its tests to run offline in CI
without model calls, Thai to render correctly, and the core to stay torch-free.

Two stacks were compared:

| | Jinja2 templates + htmx | Small SPA (React/Vite) as static files |
|---|---|---|
| Build | None. Templates and one vendored JS file ship in the wheel | Node toolchain, `npm` lockfile, a build step in CI and before every release |
| Offline tests | Every page and fragment is server HTML: `TestClient` covers all behaviour | `TestClient` sees only an empty shell; behaviour lives in JS and needs a browser test runner (Playwright, Vitest) |
| Thai rendering | Same browser engine either way: WebView2 is Chromium, which line-breaks Thai with its ICU dictionary. Depends on `lang="th"`, UTF-8 and a Thai font stack, not on the stack | same |
| Torch-free core | Adds `jinja2` (pure Python, already locked as a FastAPI-ecosystem dependency) | No Python deps, but a second language and toolchain in the repo |
| "Public API only" | Fragment routes are server code; met by rule (below) | Met naturally: the SPA calls the JSON API |

## Decision
- **Stack:** server-rendered Jinja2 templates with htmx 2.0.4 for partial
  updates. No JS build. htmx is vendored at
  `src/parlance/ui/static/vendor/htmx.min.js` (from `unpkg.com/htmx.org@2.0.4`,
  sha256 `e209dda5c8235479f3166defc7750e1dbcd5a5c1808b7792fc2e6733768fb447`)
  so the desktop app works without a network and never loads a CDN.
- **Where it lives:** `src/parlance/ui/` (router, `templates/`, `static/`),
  mounted on the API app in `api/app.py`. `GET /` redirects to `GET /ui`; UI
  routes are left out of the OpenAPI schema. Static files are under
  `/ui/static`.
- **Packaging:** the pages are part of the core install, so `uvicorn
  parlance.api.app:app` (and a later `parlance serve`) serves them in any
  browser. `jinja2` is a core dependency. Only the native window is optional:
  `pywebview` goes in a `ui` extra, imported lazily by `parlance ui`, so core
  installs and CI do not pull it.
- **Rule for "public API only":** a UI route parses form input, calls the
  *same* FastAPI dependency and function its JSON endpoint calls
  (`get_pipeline` → `TranslationPipeline.translate`, `get_review_memory` →
  `write_reviews`, and later the QA function behind `POST /qa`), and renders a
  template. Error mapping (503/502/422) is shared with the JSON endpoint, not
  copied. If a page needs something the JSON API cannot do, add it to the API
  first.

## Why
- Testability decides it. With htmx every interaction is a server response,
  so the UI tests are ordinary `TestClient` tests with the existing
  `dependency_overrides` and fakes (`FakeChatModel`), offline and model-free,
  as the epic requires. An SPA would need a browser test runner in CI to test
  the same behaviour.
- No second toolchain. The project is Python-only (ADR 0001); a Node build
  would add a lockfile, a CI job and a release step for four forms and a
  table.
- The rule above keeps the UI thin: the JSON endpoint and the UI page share
  the dependency, so a test that overrides `get_pipeline` covers both, and the
  UI cannot drift from the API's behaviour.
- Thai rendering does not separate the options, so it does not decide.

## Consequences
- Form posts need `python-multipart` (FastAPI `Form()`); it is added with the
  first form (PAR-99).
- Customer text must not be logged by UI routes, the same rule as tracing
  (PAR-27): no source or target text in log messages or error details.
- The document page (PAR-150, PAR-151) runs each document as an in-memory background
  job the page polls, and keeps the finished DOCX for an hour so it can be downloaded:
  the one piece of server state a page holds (ADR 0011).
- The terminology QA page (PAR-101) calls the same check as `POST /qa` (PAR-40).
  Its batch report is a file download, so `parlance ui` turns on pywebview's
  `ALLOW_DOWNLOADS`.
- Rich client-side interaction (live diffing, drag and drop) would be awkward
  in htmx. Revisit this if a page needs it; the JSON API stays usable by an
  SPA.
- Upgrading htmx means replacing the vendored file and updating the version
  and hash here.
- The UI revision (PAR-120) uses IBM Plex fonts, vendored the same way so
  the desktop window never loads a font from the network. They are the
  unmodified `fonts/complete/woff2` files from the npm packages
  `@ibm/plex-sans@1.1.0`, `@ibm/plex-sans-thai@1.1.0` and
  `@ibm/plex-mono@2.5.0` (via `cdn.jsdelivr.net/npm/`), in
  `src/parlance/ui/static/vendor/fonts/` with their licence `OFL.txt`
  (SIL Open Font License 1.1, Reserved Font Name "Plex", so the files are
  not subset or otherwise changed). The Thai font stack above stays as the
  fallback. Upgrading a font means replacing its files and updating the
  versions and hashes here. sha256:

  | File | sha256 |
  | --- | --- |
  | `IBMPlexSans-Regular.woff2` | `ba711a3085ff9f27440b6b9c4550cfc47c97bf36591d5da958b975bb3add8c1a` |
  | `IBMPlexSans-Medium.woff2` | `5660f8a658f8bb50dbc005232f885eadffd2bc1c235c4f6fbb63469d1f9cde6d` |
  | `IBMPlexSans-SemiBold.woff2` | `f78048030eab62e860efa39a0df79e2e5581bf122eb95b9bc42c0b8a4988d205` |
  | `IBMPlexSans-Bold.woff2` | `fa7130d854a660b39a7fc9e6e0f2dc23dba5f1346e2adea3e1fe37b6d884133d` |
  | `IBMPlexSansThai-Regular.woff2` | `0350508969dad82ffd2b7608d8299454bf19ec54e464a16a66e5a9733e83654d` |
  | `IBMPlexSansThai-Medium.woff2` | `8249537de3768f46ce7b04e9e832c47f3ffa84900bdac2b18968d431d8814c61` |
  | `IBMPlexSansThai-SemiBold.woff2` | `83f9d86c099e0006077854cac1cf6f9d3177fb0c4f356254a7d56d047c097e52` |
  | `IBMPlexSansThai-Bold.woff2` | `c65640f017e19c668aa927ec7e539d4306a8c77fec717ea979b12a1bb1c40121` |
  | `IBMPlexMono-Regular.woff2` | `ba204497f16b6d334cee9d1e963a831b73e3a56e1d6300a8489d18df7214b350` |
  | `IBMPlexMono-SemiBold.woff2` | `6a825b4824c01cbb401e829e5a066a1818411bcb3538b5a5792c5ca9b82343c3` |
