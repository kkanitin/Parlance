"""Smaller fixed test sets (PAR-96): balanced, nested, reproducible, and named in runs."""

import json
from collections import Counter
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import PROJECT_ROOT, Settings
from parlance.corpus.subset import (
    SUBSETS_NAME,
    Stratum,
    find_memory_hits,
    nested_subsets,
    stratum,
    subset_info,
    write_subsets,
)
from parlance.eval import cli as eval_cli
from parlance.eval.dataset import EvalItem, load_dataset
from parlance.pipeline.factory import build_pipeline
from tests.fakes import FakeChatModel

V02 = PROJECT_ROOT / "data" / "public" / "v0.2"
GLOSSARY_CSV = PROJECT_ROOT / "data" / "glossary.csv"


def _item(n: int, pair: str, terms: bool) -> EvalItem:
    source, target = pair.split("-")
    return EvalItem(
        id=f"seg-{n:03d}-{pair}",
        source_lang=source,
        target_lang=target,
        domain="insurance",
        doc_id="doc",
        source=f"source {n}",
        reference=f"reference {n}",
        expected_terms=["t-1"] if terms else [],
        origin="public",
    )


def _items() -> list[EvalItem]:
    # 100 per direction; 60% of each direction has expected terms.
    return [_item(n, pair, n % 5 < 3) for pair in ("en-th", "th-en") for n in range(100)]


def _shares(items: list[EvalItem]) -> dict[Stratum, float]:
    counts = Counter(stratum(i) for i in items)
    return {key: n / len(items) for key, n in counts.items()}


def test_subsets_are_nested_balanced_and_in_test_set_order() -> None:
    items = _items()
    subsets = nested_subsets(items, {"s": 20, "m": 60}, seed=1)

    small, medium = subsets["s"], subsets["m"]
    assert (len(small), len(medium)) == (20, 60)
    assert {i.id for i in small} <= {i.id for i in medium}
    for subset in (small, medium):
        shares = _shares(subset)
        for key, share in _shares(items).items():
            assert shares[key] == pytest.approx(share, abs=0.03)
        assert subset == [i for i in items if i in subset]  # test-set order


def test_memory_matches_are_a_stratum_too() -> None:
    items = _items()
    # A quarter of each direction has a memory match, independent of terms.
    hits = {i.id for n, i in enumerate(items) if n % 4 == 0}
    subsets = nested_subsets(items, {"s": 40, "m": 80}, seed=3, memory_hits=hits)
    for subset in subsets.values():
        share = sum(i.id in hits for i in subset) / len(subset)
        assert share == pytest.approx(0.25, abs=0.03)


def test_subsets_are_reproducible_for_a_seed() -> None:
    items = _items()
    first = nested_subsets(items, {"s": 20, "m": 60}, seed=1)
    assert nested_subsets(items, {"s": 20, "m": 60}, seed=1) == first
    assert nested_subsets(items, {"s": 20, "m": 60}, seed=2) != first


@pytest.mark.parametrize(
    ("sizes", "message"),
    [
        ({"s": 2, "m": 60}, "at least 4"),  # fewer than one per stratum
        ({"s": 20, "m": 201}, "at most 200"),
        ({"s": 60, "m": 20}, "increase"),
    ],
)
def test_bad_sizes_are_refused(sizes: dict[str, int], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        nested_subsets(_items(), sizes, seed=1)


def test_written_subsets_copy_lines_and_are_recognised(tmp_path: Path) -> None:
    test_set = tmp_path / "test_set.jsonl"
    test_set.write_text(
        "".join(i.model_dump_json() + "\n" for i in _items()), encoding="utf-8", newline="\n"
    )
    written = write_subsets(test_set, {"s": 20, "m": 60}, seed=1)

    assert [p.name for p in written] == ["test_set.s.jsonl", "test_set.m.jsonl"]
    full_lines = set(test_set.read_text(encoding="utf-8").splitlines())
    small = tmp_path / "test_set.s.jsonl"
    assert set(small.read_text(encoding="utf-8").splitlines()) <= full_lines
    record = json.loads((tmp_path / SUBSETS_NAME).read_text(encoding="utf-8"))
    assert record["seed"] == 1
    assert record["subsets"]["m"]["items"] == 60

    info = subset_info(small)
    assert info is not None
    assert (info["name"], info["items"], info["of"]) == ("s", 20, 200)
    assert info["matches_record"] is True
    assert subset_info(test_set) is None

    small.write_text(small.read_text(encoding="utf-8") + "\n", encoding="utf-8")  # edited
    edited = subset_info(small)
    assert edited is not None
    assert edited["matches_record"] is False


@pytest.mark.parametrize("folder", ["v0.2", "v0.3", "ja-v0.1", "vi-v0.1", "th-fleurs-v0.1"])
def test_published_subsets_match_their_record(folder: str) -> None:
    """The committed S and M files are what the command generates, and stay balanced."""
    dataset = PROJECT_ROOT / "data" / "public" / folder
    full = load_dataset(dataset / "test_set.jsonl")
    record = json.loads((dataset / SUBSETS_NAME).read_text(encoding="utf-8"))
    memory = record["translation_memory"]
    settings = Settings.model_validate(
        {
            "embedder": memory["embedder"],
            "memory_limit": memory["limit"],
            "memory_min_score": memory["min_score"],
        }
    )
    pipeline = build_pipeline(
        settings, glossary_csv=dataset / "glossary.csv", memory_file=dataset / memory["file"]
    )
    hits = find_memory_hits(full, pipeline.prepare)
    assert len(hits) == memory["items_with_a_match"]
    sizes = {name: entry["items"] for name, entry in record["subsets"].items()}
    expected = nested_subsets(full, sizes, seed=record["seed"], memory_hits=hits)
    for name in sizes:
        published = load_dataset(dataset / record["subsets"][name]["file"])
        assert [i.id for i in published] == [i.id for i in expected[name]]
        info = subset_info(dataset / record["subsets"][name]["file"])
        assert info is not None
        assert info["matches_record"] is True
        directions = Counter(i.pair_label for i in published)
        # Directions are strata, so each gets its share up to rounding (v0.2: exactly half).
        assert len(directions) == 2, directions
        assert abs(directions.most_common()[0][1] - directions.most_common()[1][1]) <= 2
        for direction in directions:
            part = [i for i in published if i.pair_label == direction]
            whole = [i for i in full if i.pair_label == direction]
            for has in (lambda i: bool(i.expected_terms), lambda i: i.id in hits):
                share = sum(map(has, part)) / len(part)
                assert share == pytest.approx(sum(map(has, whole)) / len(whole), abs=0.05)


def test_eval_names_the_subset_in_manifest_and_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings.model_validate({"embedder": "hashing"})
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = ["eval", "--set", str(V02 / "test_set.s.jsonl"), "--modes", "plain", "--quiet"]
    args += ["--glossary-csv", str(GLOSSARY_CSV), "--out", str(tmp_path), "--limit", "2"]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["subset"]["name"] == "s"
    assert manifest["subset"]["of"] == 622
    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "Subset **S**" in summary
