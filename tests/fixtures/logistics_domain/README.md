# Toy domain: `logistics` (synthetic)

The worked example for the [new-domain playbook](../../../docs/playbook-new-domain.md).
English↔Thai shipping terminology, written for this repository. **Synthetic**: no
customer or public document went into it. **Unreviewed**: every test item is
`review_status: pending`, and no native speaker has checked the Thai.

| File | Contents |
|---|---|
| `glossary.csv` | 8 terms (`log-001`…`log-008`), en→th, 4 with forbidden variants |
| `translation_memory.csv` | 6 approved en→th pairs |
| `test_set.jsonl` | 8 items (6 en→th, 2 th→en) from 3 documents, none in the memory |

It is small enough to run offline: `tests/unit/test_playbook_new_domain.py` runs every
playbook command against it with a fake model, and
`tests/integration/test_playbook_new_domain.py` imports it into Postgres. Its scores
mean nothing; it exists to prove the playbook's commands work.
