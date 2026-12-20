"""Command groups that build the whole pipeline, registered by `parlance.cli`.

`terminology_qa` is `parlance qa`; `translation_memory` is `parlance memory` and
`parlance review`. They sit in the entry-point layer (ADR 0015) because they build back-ends
through `pipeline.factory`, which their feature packages, one layer below the pipeline,
may not import.
"""
