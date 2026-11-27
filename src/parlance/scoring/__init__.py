"""Translation scoring (PAR-188, ADR 0014): measure a translation, change nothing.

A scorecard has four layers per segment and per document: L1 hard gates (deterministic,
a failure is critical), L2 terminology, L3 an automatic metric and L4 an MQM score from
an LLM judge, combined with fixed weights from `Settings`. A layer that did not run is
`None` with a reason, never 0. Only scores, gate results and error metadata are stored;
spans and explanations go in the response only, so no customer text is persisted.
"""
