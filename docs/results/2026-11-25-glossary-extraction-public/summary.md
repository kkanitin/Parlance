# Glossary candidate extraction on the public datasets (PAR-70)

How much of a known glossary `parlance glossary extract` recovers from a dataset's own
aligned pairs, and how much of its output is usable. Statistical extractor only (PAR-68),
default options (`min_count` 3, up to 5 tokens). Offline and deterministic: no model call.

## Target (set before the measured run)

**At least 70% of the v0.2 glossary terms in the top 100 candidates, in both directions
(en→th and th→en).** This is the target proposed in PAR-70, unchanged.

Stated up front: v0.2 was the development set while the extractor was built (PAR-68), so
it is not held out. The development check in the PAR-68 commit was 18 of 28 terms (64%) in
the top 100 in both directions, below the target. The defaults were not tuned on ja-v0.1,
vi-v0.1 or th-fleurs-v0.1, which were not run before this measurement.

Results follow in the next commit.
