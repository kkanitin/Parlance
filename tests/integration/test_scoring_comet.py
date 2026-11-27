"""Real COMET and COMET-QE on one pair (PAR-193). Run with:

    uv sync --extra comet && uv run pytest -m comet

Downloads `Unbabel/wmt22-comet-da` and `Unbabel/wmt20-comet-qe-da` on first use.
"""

import pytest

from parlance.scoring.metrics import CometMetric

pytestmark = pytest.mark.comet

SOURCE = "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัยภายในสามสิบวัน"
GOOD = "The insured must pay the premium within thirty days."
BAD = "The insurer may refuse the premium after thirty days."
REFERENCE = "The insured shall pay the premium within thirty days."


@pytest.fixture(autouse=True)
def _needs_comet() -> None:
    pytest.importorskip("comet", reason="needs the comet extra: uv sync --extra comet")


def test_comet_scores_one_real_pair() -> None:
    metric = CometMetric("Unbabel/wmt22-comet-da", needs_reference=True)
    good, bad = metric.segments([SOURCE, SOURCE], [GOOD, BAD], [REFERENCE, REFERENCE])
    assert 0 <= bad < good <= 100


def test_comet_qe_scores_one_real_pair_without_a_reference() -> None:
    metric = CometMetric("Unbabel/wmt20-comet-qe-da", needs_reference=False)
    good, bad = metric.segments([SOURCE, SOURCE], [GOOD, BAD], None)
    assert 0 <= bad <= 100
    assert 0 <= good <= 100
