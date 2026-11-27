"""Per-document state for the eval's document-context features (PAR-176).

An eval item is one segment of a document. The `summary`, `defined_terms` and `window`
features need the whole document, not just the items being scored:

- **Order.** A document's items are the full test set's lines with its `doc_id` and
  direction, in file order: the order the corpus builder wrote the aligned segments in.
  The window is built from that list, so a `--limit` run still sees the right neighbours.
- **Window.** Preceding and following *sources* come from that list. Preceding *targets*
  are the model's own outputs for the earlier items of the same chain, never the
  references. An earlier item that failed leaves no target.
- **Summary and defined terms.** Computed once per document, direction and model through
  `TranslationPipeline.document_context` (its caches are thread-safe and shared, so the
  variants of one model make one call). The cost of those calls is charged to the first
  item of each (variant, document, direction) in item order, at the price the call had
  when it was made, so every variant that uses them pays for them and Δ cost per segment
  stays honest. The run itself paid once per model.

`window` is refused, with a clear error, on a fixed subset (`.s` / `.m` and the PAR-199
tuning and held-out sets: neighbours are missing) and on test sets of unrelated sentences
(FLEURS), where there is no order.
"""

import json
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from parlance.errors import RequestError
from parlance.eval.dataset import EvalItem, load_dataset
from parlance.models import DefinedTerm, TranslationRequest
from parlance.pipeline.modes import Variant
from parlance.pipeline.runner import DocumentContext

ContextFunction = Callable[[TranslationRequest, str], DocumentContext]


class DocumentFeatureError(RequestError):
    """The test set cannot support a document-context feature (no order, a subset)."""


DocumentKey = tuple[str, str]  # (doc_id, pair label)


def document_key(item: EvalItem) -> DocumentKey:
    return item.doc_id, item.pair_label


def ordered_documents(items: Sequence[EvalItem]) -> dict[DocumentKey, list[EvalItem]]:
    """Each document's items per direction, in file order."""
    documents: dict[DocumentKey, list[EvalItem]] = {}
    for item in items:
        documents.setdefault(document_key(item), []).append(item)
    return documents


def unordered_documents(test_set: Path) -> list[str]:
    """`doc_id`s whose source format has no document order (`sources.json` beside the set)."""
    from parlance.corpus.sentence_pairs import has_document_context  # noqa: PLC0415

    sources = test_set.parent / "sources.json"
    if not sources.is_file():
        return []
    data = json.loads(sources.read_text(encoding="utf-8"))
    return [
        str(d["doc_id"])
        for d in data.get("documents", [])
        if d.get("format") and not has_document_context(d["format"])
    ]


def check_window_allowed(test_set: Path, items: Sequence[EvalItem]) -> None:
    """Raise `DocumentFeatureError` when `window` cannot run on ``test_set``."""
    # Imported here: `corpus.subset` imports the eval runner, which imports this module.
    from parlance.corpus.subset import subset_info  # noqa: PLC0415

    subset = subset_info(test_set)
    if subset is not None:
        raise DocumentFeatureError(
            f"the window feature needs the whole test set, in order; {test_set.name} is the "
            f"fixed subset {subset.get('name', '?')!r}, which drops neighbouring segments. "
            "Run it on the full test_set.jsonl."
        )
    unordered = set(unordered_documents(test_set)) & {i.doc_id for i in items}
    if unordered:
        raise DocumentFeatureError(
            "the window feature needs documents in order; "
            f"{', '.join(sorted(unordered))} are unrelated sentences (no document order)."
        )


class EvalDocuments:
    """The documents of one eval run and their document-level context."""

    def __init__(
        self,
        documents: dict[DocumentKey, list[EvalItem]],
        context: ContextFunction | None,
        *,
        window_size: int = 2,
    ) -> None:
        if window_size < 1:
            raise ValueError(f"window_size must be at least 1, got {window_size}")
        self._documents = documents
        self._position = {
            item.id: (key, n) for key, chain in documents.items() for n, item in enumerate(chain)
        }
        self._context = context
        self.window_size = window_size
        self._records: dict[tuple[DocumentKey, str], DocumentContext] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_test_set(
        cls, test_set: Path, context: ContextFunction | None, *, window_size: int = 2
    ) -> "EvalDocuments":
        """The whole test set's documents (also for a `--limit` run)."""
        return cls(ordered_documents(load_dataset(test_set)), context, window_size=window_size)

    def text(self, key: DocumentKey) -> str:
        """The document's whole source, one item per line: what the summary reads."""
        return "\n".join(item.source for item in self._documents.get(key, []))

    def context(self, item: EvalItem, request: TranslationRequest, model: str) -> DocumentContext:
        """The summary and defined terms for ``item``'s document (raises `ModelCallError`)."""
        if self._context is None:
            raise ValueError("this run has no document context function")
        key = document_key(item)
        context = self._context(request, self.text(key))
        with self._lock:
            self._records.setdefault((key, model), context)
        return context

    def window(self, item: EvalItem, previous: dict[str, str | None]) -> dict[str, Any]:
        """`TranslationRequest` window fields; ``previous`` maps item id to its output."""
        key, n = self._position.get(item.id, (document_key(item), -1))
        chain = self._documents.get(key, [])
        if n < 0:
            return {}
        before = chain[max(0, n - self.window_size) : n]
        after = chain[n + 1 : n + 1 + self.window_size]
        targets = [previous.get(i.id) for i in before]
        return {
            "preceding_source": [i.source for i in before],
            "following_source": [i.source for i in after],
            "preceding_target": [t for t in targets if t],
        }

    def records(self) -> list[dict[str, Any]]:
        """Each document's summary and defined terms per model, for the run directory."""
        rows = []
        for (key, model), context in sorted(self._records.items()):
            rows.append(
                {
                    "doc_id": key[0],
                    "pair": key[1],
                    "model": model,
                    "summary": context.summary.text if context.summary else None,
                    "defined_terms": [t.model_dump() for t in context.defined_terms.terms]
                    if context.defined_terms
                    else None,
                    "found_terms": context.defined_terms.found if context.defined_terms else None,
                    "cost": context.call_usage.model_dump(),
                    "warnings": context.warnings,
                }
            )
        return rows

    def defined_terms(self, key: DocumentKey) -> list[DefinedTerm]:
        """Every defined-term rendering this run got for the document, any model."""
        seen: dict[tuple[str, str], DefinedTerm] = {}
        for (record_key, _model), context in sorted(self._records.items()):
            if record_key == key and context.defined_terms is not None:
                for term in context.defined_terms.terms:
                    seen.setdefault((term.source_term, term.target_term), term)
        return list(seen.values())


def needs_documents(variant: Variant) -> bool:
    features = variant.features
    return features.summary or features.defined_terms or features.window


def charged_items(items: Sequence[EvalItem], variants: Sequence[Variant]) -> set[tuple[str, str]]:
    """(item id, variant label) pairs that carry their document's context cost.

    The first item of each (variant, document, direction) in item order: fixed by the
    test set, so results never depend on ``concurrency``.
    """
    charged: set[tuple[str, str]] = set()
    for variant in variants:
        if not (variant.features.summary or variant.features.defined_terms):
            continue
        seen: set[DocumentKey] = set()
        for item in items:
            key = document_key(item)
            if key not in seen:
                seen.add(key)
                charged.add((item.id, variant.label))
    return charged
