"""Optional naturalize pass: rewrite the target draft natively, keep it only if gates pass
(PAR-220, epic PAR-217).

- `rewriter.py`: one call rewrites the target drafts so they read as if written natively
  for their genre. The source is not in the prompt: that removes the pull toward the
  source's structure (translationese).
- `guard.py`: per segment, the rewrite is kept only if no L1 gate (PAR-191) fails on it
  with evidence the draft did not have, and L2 term adherence does not drop.
- `meaning.py` (PAR-237): then a model that sees the source, the draft and the rewrite
  rejects a rewrite that adds, drops or changes meaning the draft did not.
"""
