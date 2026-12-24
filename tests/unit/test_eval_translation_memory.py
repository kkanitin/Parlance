"""Translation memory in evaluation: leakage guard, hit rate, run outputs."""

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.dataset import load_dataset
from parlance.eval.report import summarize
from parlance.eval.runner import LEAKAGE_RULE, run_eval
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair, Mode, TranslationMemoryEntry
from parlance.pipeline.modes import feature_variant
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
MEMORY_CSV = ROOT / "data" / "translation_memory.csv"


def _entry(source: str, target: str) -> TranslationMemoryEntry:
    return TranslationMemoryEntry(
        source_lang="en",
        target_lang="th",
        source_locale="en-GB",
        target_locale="th-TH",
        domain="insurance",
        source_text=source,
        target_text=target,
        origin="synthetic",
    )


@pytest.fixture
def leaky_setup(
    glossary_terms: list[GlossaryTerm],
) -> tuple[TranslationPipeline, FakeChatModel, InMemoryTranslationMemoryRepository]:
    item = load_dataset(SMOKE)[0]  # syn-001, the fire indemnity sentence
    memory = InMemoryTranslationMemoryRepository(
        HashingEmbedder(),
        [
            _entry(item.source, item.reference),  # the item itself: must never be retrieved
            _entry(item.source.upper(), "ข้อความอื่น"),  # same source, other wording
            _entry("A completely different sentence.", item.reference),  # same reference
            _entry(
                "The insurer shall indemnify the insured for loss caused by flood.",
                "ผู้รับประกันภัยจะชดใช้ค่าสินไหมทดแทนให้แก่ผู้เอาประกันภัยสำหรับความเสียหายที่เกิดจากอุทกภัย",
            ),
        ],
    )
    chat = FakeChatModel()
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=memory,
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=chat,
    )
    return pipeline, chat, memory


def test_items_own_reference_is_never_retrieved(
    leaky_setup: tuple[TranslationPipeline, FakeChatModel, InMemoryTranslationMemoryRepository],
    glossary_terms: list[GlossaryTerm],
    en_th: LangPair,
) -> None:
    pipeline, chat, memory = leaky_setup
    item = load_dataset(SMOKE)[0]
    # Without the guard the item's own translation is among the top (score 1.0) matches.
    unguarded = memory.search(en_th, "insurance", item.source, 3)
    assert any(m.target_text == item.reference and m.score == 1.0 for m in unguarded)

    [result] = run_eval([item], [Mode.FULL], pipeline.translate, glossary_terms)
    assert result.memory_matches == 1
    assert result.result is not None
    [example] = result.result.memory
    assert example.target_text.endswith("อุทกภัย")
    assert item.reference not in chat.prompts[0][1]
    assert "ข้อความอื่น" not in chat.prompts[0][1]


def test_exclusion_covers_sentences_of_a_multi_sentence_item(en_th: LangPair) -> None:
    sentence = "The policy will be cancelled."
    memory = InMemoryTranslationMemoryRepository(
        HashingEmbedder(), [_entry(sentence, "กรมธรรม์จะถูกยกเลิก")]
    )
    item_source = f"Premium is overdue. {sentence}"
    assert memory.search(en_th, "insurance", sentence, 3)
    assert memory.search(en_th, "insurance", sentence, 3, exclude=[item_source]) == []


def test_summary_reports_memory_hit_rate_only_for_memory_modes(
    leaky_setup: tuple[TranslationPipeline, FakeChatModel, InMemoryTranslationMemoryRepository],
    glossary_terms: list[GlossaryTerm],
) -> None:
    pipeline, _, _ = leaky_setup
    items = [i for i in load_dataset(SMOKE) if i.pair_label == "en->th"][:2]
    results = run_eval(items, [Mode.GLOSSARY, Mode.FULL], pipeline.translate, glossary_terms)
    rows = {r.mode: r for r in summarize(results)}
    assert rows["glossary"].memory_hit_rate is None
    assert rows["full"].memory_hit_rate == 0.5  # only syn-001 has a (non-leaked) match
    assert all(r.memory_matches == 0 for r in results if r.mode == "glossary")


def test_eval_cli_glossary_vs_full_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = [
        "eval",
        "--set",
        str(SMOKE),
        "--modes",
        "glossary,full",
        "--glossary-csv",
        str(GLOSSARY_CSV),
        "--memory-file",
        str(MEMORY_CSV),
        "--out",
        str(tmp_path),
    ]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()

    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "TM hit rate" in summary
    assert "## Difference vs `glossary`" in summary
    assert "| en->th | full |" in summary
    assert "Leakage guard:" in summary

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    memory = manifest["translation_memory"]
    assert memory["source"] == MEMORY_CSV.as_posix()
    assert memory["snapshot"]["rows"] == 24
    assert memory["snapshot"]["embedder"] == "hashing-trigram"
    assert len(memory["snapshot"]["sha256"]) == 64
    assert memory["leakage_rule"] == LEAKAGE_RULE

    lines = [
        json.loads(line)
        for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    full = [r for r in lines if r["mode"] == "full"]
    assert sum(r["memory_matches"] > 0 for r in full) >= 5
    assert all(r["memory_matches"] == 0 for r in lines if r["mode"] == "glossary")
    assert all(len(r["memory_scores"]) == r["memory_matches"] for r in lines)


def test_eval_cli_without_memory_modes_records_no_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = ["eval", "--set", str(SMOKE), "--modes", "plain", "--glossary-csv", str(GLOSSARY_CSV)]
    result = CliRunner().invoke(cli.app, [*args, "--out", str(tmp_path), "--limit", "1"])
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["translation_memory"]["source"] == "none"
    assert manifest["translation_memory"]["snapshot"]["rows"] == 0


def test_custom_feature_set_with_memory_uses_leakage_guard(
    leaky_setup: tuple[TranslationPipeline, FakeChatModel, InMemoryTranslationMemoryRepository],
    glossary_terms: list[GlossaryTerm],
) -> None:
    pipeline, chat, _ = leaky_setup
    item = load_dataset(SMOKE)[0]
    variant = feature_variant(["memory", "glossary"])
    [result] = run_eval([item], [variant], pipeline.translate, glossary_terms)
    assert result.mode == "llm[glossary+memory]"
    assert result.features == ["glossary", "memory"]
    assert result.result is not None
    # Only the flood example survives; the item itself and its reference are excluded.
    assert [m.source_text for m in result.result.memory] == [
        "The insurer shall indemnify the insured for loss caused by flood."
    ]
    _, user = chat.prompts[0]
    assert "Required terminology" in user
    assert "Domain:" not in user
    [row] = summarize([result])
    assert row.mode == "llm[glossary+memory]"
    assert row.memory_hit_rate == 1.0


def test_eval_cli_custom_feature_sets_recorded_in_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = [
        "eval",
        "--set",
        str(SMOKE),
        "--modes",
        "glossary",
        "--features",
        "memory,glossary",
        "--features",
        "glossary , memory",  # same set: deduplicated by label
        "--glossary-csv",
        str(GLOSSARY_CSV),
        "--memory-file",
        str(MEMORY_CSV),
        "--out",
        str(tmp_path),
    ]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["modes"] == ["glossary", "llm[glossary+memory]"]
    assert manifest["feature_sets"]["llm[glossary+memory]"] == {
        "engine": "llm",
        "machine": None,
        "domain": False,
        "glossary": True,
        "register": False,
        "context": False,
        "memory": True,
        "refine": False,
        "naturalize": False,
        "language_pack": False,
        "genre_conventions": False,
        "genre_rewrite": False,
        "locale_formatting": False,
        "stable_prefix": False,
        "summary": False,
        "defined_terms": False,
        "window": False,
    }
    assert manifest["feature_sets"]["glossary"]["memory"] is False
    assert manifest["translation_memory"]["source"] == MEMORY_CSV.as_posix()
    lines = [
        json.loads(line)
        for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    custom = [r for r in lines if r["mode"] == "llm[glossary+memory]"]
    assert len(custom) == 10
    assert sum(r["memory_matches"] > 0 for r in custom) >= 5
    # Leakage guard: no retrieved example is the item's own reference.
    for r in custom:
        assert all(m["target_text"] != r["reference"] for m in r["result"]["memory"])
    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "| en->th | llm[glossary+memory] |" in summary


def test_eval_cli_rejects_unknown_feature() -> None:
    args = ["eval", "--set", str(SMOKE), "--features", "glossary,telepathy"]
    result = CliRunner().invoke(cli.app, [*args, "--glossary-csv", str(GLOSSARY_CSV)])
    assert result.exit_code == 2
    assert "telepathy" in result.output


def test_eval_cli_ablation_runs_every_leave_one_out_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = ["eval", "--set", str(SMOKE), "--ablation", "--limit", "2"]
    args += ["--glossary-csv", str(GLOSSARY_CSV), "--memory-file", str(MEMORY_CSV)]
    result = CliRunner().invoke(cli.app, [*args, "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    expected = [
        "glossary",
        "full",
        "full-minus-domain",
        "full-minus-glossary",
        "full-minus-register",
        "full-minus-context",
        "full-minus-memory",
    ]
    assert f"Ablation: 7 modes ({', '.join(expected)}) x 2 items = about 14 model calls" in (
        result.output
    )
    [run_dir] = tmp_path.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["modes"] == expected
    assert manifest["feature_sets"]["full-minus-memory"]["memory"] is False
    assert manifest["translation_memory"]["source"] == MEMORY_CSV.as_posix()
    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "## Feature contribution" in summary
    for feature in ["domain", "glossary", "register", "context", "memory"]:
        assert f"| en->th | {feature} |" in summary
    assert "to `--modes`" not in summary  # nothing missing


def test_eval_cli_ablation_and_modes_are_exclusive() -> None:
    args = ["eval", "--set", str(SMOKE), "--ablation", "--modes", "plain"]
    result = CliRunner().invoke(cli.app, [*args, "--glossary-csv", str(GLOSSARY_CSV)])
    assert result.exit_code == 2
    # Rich colours option names when it detects CI (GITHUB_ACTIONS), so strip ANSI codes.
    output = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    assert "use either --modes or --ablation" in output
