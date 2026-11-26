"""Document-level context for translation prompts (PAR-155).

- `summary.py`: one model call per document and direction states its purpose, parties
  and register (PAR-171).
- `defined_terms.py`: the terms a document defines, pinned to one rendering (PAR-172).
- `cache.py`: the per-document cache both use, so one document costs one call.

Pure modules: the caller (document translation, the eval) decides when to compute them
and puts the results in each `TranslationRequest`.
"""
