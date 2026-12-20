"""Translation metrics, shared by eval, translation scoring and terminology QA.

- chrF (sacrebleu): character n-gram F-score. Works for Thai without word
  segmentation, which is why it is the primary automatic metric here.
- Terminology accuracy: share of labelled expected terms whose approved target
  term appears in the output (micro-averaged), plus forbidden-variant count.
- COMET (optional extra ``comet``): neural metric; pulls torch.
"""

import threading
from collections.abc import Sequence
from typing import Any

from sacrebleu.metrics.chrf import CHRF

from parlance.models import TermReport


def chrf(hypotheses: Sequence[str], references: Sequence[str]) -> float:
    """Corpus-level chrF (0-100)."""
    if not hypotheses:
        return float("nan")
    return float(CHRF().corpus_score(list(hypotheses), [list(references)]).score)


def term_accuracy(reports: Sequence[TermReport]) -> float | None:
    """Micro-averaged: total hits / total expected terms. None if nothing expected."""
    hits = sum(len(r.hit) for r in reports)
    total = hits + sum(len(r.missed) for r in reports)
    return None if total == 0 else hits / total


def forbidden_count(reports: Sequence[TermReport]) -> int:
    """Number of outputs x terms where a forbidden variant was used."""
    return sum(len(r.forbidden_used) for r in reports)


class CometUnavailableError(RuntimeError):
    """COMET extra not installed."""


def comet_scores(
    sources: Sequence[str],
    hypotheses: Sequence[str],
    references: Sequence[str],
    model_name: str = "Unbabel/wmt22-comet-da",
) -> list[float]:
    """Segment-level COMET scores. Downloads the model on first use."""
    data = [
        {"src": s, "mt": h, "ref": r}
        for s, h, r in zip(sources, hypotheses, references, strict=True)
    ]
    return comet_predict(model_name, data)


def comet_qe_scores(
    sources: Sequence[str],
    hypotheses: Sequence[str],
    model_name: str = "Unbabel/wmt20-comet-qe-da",
) -> list[float]:
    """Segment-level scores of a reference-free COMET model (quality estimation)."""
    data = [{"src": s, "mt": h} for s, h in zip(sources, hypotheses, strict=True)]
    return comet_predict(model_name, data)


_COMET_MODELS: dict[str, Any] = {}
_COMET_LOCK = threading.Lock()


def comet_predict(model_name: str, data: list[dict[str, str]]) -> list[float]:
    """Raw segment scores of COMET model ``model_name`` (loaded once per process).

    ``data`` rows have "src", "mt" and, for a reference-based model, "ref". Serialised
    by a lock: one model call at a time, as the model is not thread-safe.
    """
    try:
        from comet import download_model, load_from_checkpoint  # noqa: PLC0415
    except ImportError as exc:
        raise CometUnavailableError("Install with `uv sync --extra comet`") from exc
    with _COMET_LOCK:
        model = _COMET_MODELS.get(model_name)
        if model is None:
            model = load_from_checkpoint(download_model(model_name))
            _COMET_MODELS[model_name] = model
        output = model.predict(data, batch_size=8, gpus=0, progress_bar=False)
    return [float(x) for x in output.scores]
