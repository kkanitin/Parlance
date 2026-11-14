"""Feature contribution table: arithmetic on synthetic summary rows."""

from pathlib import Path

import pytest

from parlance.eval.dataset import load_dataset
from parlance.eval.report import SummaryRow, render_contributions, summarize
from parlance.eval.runner import run_eval
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest, TranslationResult
from parlance.pipeline.modes import LEAVE_ONE_OUT_MODES
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]


def _row(mode: str, pair: str = "en->th", **values: object) -> SummaryRow:
    defaults: dict[str, object] = {
        "n": 10,
        "errors": 0,
        "chrf": 50.0,
        "term_accuracy": 0.5,
        "forbidden": 2,
        "memory_hit_rate": None,
        "comet": None,
        "avg_latency_ms": 1000.0,
        "cost_usd": 0.01,
    }
    return SummaryRow.model_validate({"pair": pair, "mode": mode, **defaults, **values})


def _ablation_rows(pair: str = "en->th") -> list[SummaryRow]:
    return [_row(m.value, pair) for m in LEAVE_ONE_OUT_MODES]


def test_contribution_is_full_minus_leave_one_out() -> None:
    rows = [
        _row(
            "full",
            chrf=60.0,
            term_accuracy=0.9,
            forbidden=0,
            avg_latency_ms=1300.0,
            cost_usd=0.015,
            errors=1,
        ),
        *_ablation_rows(),
    ]
    rows[1 + LEAVE_ONE_OUT_MODES.index(Mode.FULL_MINUS_GLOSSARY)] = _row(
        "full-minus-glossary",
        chrf=55.5,
        term_accuracy=0.4,
        forbidden=3,
        avg_latency_ms=1100.0,
        cost_usd=0.0125,
        errors=2,
    )
    text = "\n".join(render_contributions(rows))
    assert "| en->th | glossary | +4.5 | +50 | -3 | +0.0025 | +200 | 1 / 2 |" in text
    assert "| en->th | memory | +10.0 | +40 | -2 | +0.0050 | +300 | 1 / 0 |" in text
    assert "Add" not in text  # every needed mode is present


def test_missing_values_render_as_dash() -> None:
    rows = [_row("full", chrf=None, term_accuracy=None, cost_usd=None), *_ablation_rows()]
    text = "\n".join(render_contributions(rows))
    assert "| en->th | domain | – | – | +0 | – | +0 | 0 / 0 |" in text


def test_note_names_missing_modes_and_partial_table_is_kept() -> None:
    rows = [_row("full"), _row("full-minus-memory"), _row("glossary")]
    text = "\n".join(render_contributions(rows))
    assert "| en->th | memory |" in text
    assert "| en->th | domain |" not in text
    assert (
        "Add `full-minus-context`, `full-minus-domain`, `full-minus-glossary`, "
        "`full-minus-register` to `--modes` (or run `--ablation`)" in text
    )


def test_note_only_when_full_is_missing() -> None:
    text = "\n".join(render_contributions([_row("full-minus-memory")]))
    assert "| Pair | Feature |" not in text
    assert "`full`" in text
    assert "`full-minus-domain`" in text


def test_tables_are_per_pair() -> None:
    rows = [_row("full"), *_ablation_rows(), _row("full", "th->en"), *_ablation_rows("th->en")]
    lines = render_contributions(rows)
    assert sum(line.startswith("| th->en |") for line in lines) == len(LEAVE_ONE_OUT_MODES)
    assert sum(line.startswith("| en->th |") for line in lines) == len(LEAVE_ONE_OUT_MODES)


@pytest.mark.parametrize("modes", [["plain", "glossary"], ["google"], ["llm[glossary+memory]"]])
def test_no_section_without_ablation_modes(modes: list[str]) -> None:
    assert render_contributions([_row(m) for m in modes]) == []


def test_errored_items_excluded_consistently_with_summarize(
    glossary_terms: list[GlossaryTerm],
) -> None:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=FakeChatModel(),
    )

    def translate(request: TranslationRequest) -> TranslationResult:
        if request.mode is Mode.FULL_MINUS_GLOSSARY and "indemnify" in request.text:
            raise TimeoutError("simulated")
        return pipeline.translate(request)

    items = load_dataset(ROOT / "tests" / "fixtures" / "smoke.jsonl")
    results = run_eval(items, [Mode.FULL, *LEAVE_ONE_OUT_MODES], translate, glossary_terms)
    rows = summarize(results)
    by_key = {(r.pair, r.mode): r for r in rows}
    full, without = by_key[("en->th", "full")], by_key[("en->th", "full-minus-glossary")]
    assert without.errors == 1
    assert full.errors == 0
    assert without.chrf is not None
    assert full.chrf is not None
    expected = f"| en->th | glossary | {full.chrf - without.chrf:+.1f} |"
    lines = render_contributions(rows)
    assert any(line.startswith(expected) for line in lines), lines
    assert any(line.endswith("| 0 / 1 |") for line in lines)
