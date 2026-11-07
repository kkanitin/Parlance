# Git

> **Summary:** How to write commit messages: `type(topic): [TICKET,EPIC] message`,
> with the Jira story key first and its epic key second.
>
> **Contents:** commit message format, types, topics, ticket keys, message text,
> examples.

## Commit message format

```
type(topic): [TICKET,EPIC] message
```

Example:

```
feat(translation-memory): [PAR-3,PAR-1] import approved pairs from CSV and JSONL
```

### Type

One of:

| Type | Use for |
| --- | --- |
| `feat` | New behaviour for users (CLI, API, eval output) |
| `fix` | A bug fix |
| `docs` | Documentation only (README, ADRs, dataset cards, `agent/docs/`) |
| `test` | Adding or fixing tests only |
| `refactor` | Code change that keeps behaviour the same |
| `perf` | Faster or cheaper with the same results |
| `ci` | GitHub Actions workflows |
| `build` | Dependencies, `pyproject.toml`, `uv.lock`, Docker |
| `chore` | Anything else (ignore files, tooling config) |

### Topic

Required. The area the change touches, in kebab-case. Prefer a module or
subject name, spelled out in full: `translation-memory`, `glossary`, `eval`,
`corpus`, `api`, `cli`, `profiles`, `prompts`, `pipeline`, `dataset`.
Use the feature name when a change spans modules (e.g. `local-llm`,
`terminology-qa`).

### Ticket keys

- In square brackets, comma-separated, no spaces: the story (or task or bug)
  key first, then its epic key: `[PAR-34,PAR-22]`.
- If the work is tracked directly on an epic with no story, give only the
  epic: `[PAR-24]`.
- If there is no ticket at all (e.g. a small `chore`), leave out the brackets:
  `chore(git): ignore local scratch files`. Don't invent a key.

### Message

- Imperative mood, lowercase first word, no full stop at the end: "add",
  "fix", "record", not "added" or "adds".
- Keep the whole subject line under 100 characters.
- Say what changes for the user or the code, not which files you edited.
- Add a body after a blank line when the reason isn't obvious: why the change
  is needed, and anything a reviewer should check.

## Examples

```
feat(terminology-qa): [PAR-38,PAR-23] check a translation against the glossary without a model call
feat(local-llm): [PAR-34,PAR-22] compare models in one eval run
fix(eval): [PAR-36,PAR-22] count numbered-output failures per variant
docs(dataset): [PAR-30,PAR-21] publish reviewed test set as v0.2
docs(results): [PAR-24] add ablation run on the public test set
chore(git): ignore JetBrains shared run configurations
```
