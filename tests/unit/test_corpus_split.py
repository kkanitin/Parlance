"""Tuning and held-out sets (PAR-199): reproducible, disjoint by text, named in runs."""

import json
from collections import Counter
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import PROJECT_ROOT, Settings
from parlance.corpus.split import (
    HELD_OUT,
    SPLIT_NAME,
    TUNING,
    base_id,
    held_out_pool,
    tuning_split,
    write_split,
)
from parlance.corpus.subset import find_memory_hits, nested_subsets, subset_info
from parlance.eval.dataset import EvalItem, load_dataset
from parlance.eval.document_state import DocumentFeatureError, check_window_allowed
from parlance.eval.report import _subset_line
from parlance.pipeline.factory import build_pipeline

SPLIT_FOLDERS = ["v0.2", "v0.3"]  # the published tuning/held-out splits


def _item(n: int, pair: str, terms: bool) -> EvalItem:
    source, target = pair.split("-")
    english, thai = f"english {n}", f"thai {n}"
    return EvalItem(
        id=f"seg-{n:03d}-{pair}",
        source_lang=source,
        target_lang=target,
        domain="insurance",
        doc_id="doc",
        source=english if source == "en" else thai,
        reference=thai if source == "en" else english,
        expected_terms=["t-1"] if terms else [],
        origin="public",
    )


def _items() -> list[EvalItem]:
    # 100 per direction, mirrored like the public sets; 60% have expected terms.
    return [_item(n, pair, n % 5 < 3) for pair in ("en-th", "th-en") for n in range(100)]


def _texts(items: list[EvalItem]) -> set[str]:
    return {" ".join(t.split()) for item in items for t in (item.source, item.reference)}


def test_base_id_strips_the_direction() -> None:
    assert base_id("life-act-s14.3-en-th") == "life-act-s14.3"
    assert base_id("life-act-s14.3-th-en") == "life-act-s14.3"
    assert base_id("no-suffix") == "no-suffix"


def test_held_out_pool_leaves_out_mirrored_twins_and_shared_text() -> None:
    items = _items()
    excluded = [items[0]]  # seg-000-en-th; its twin seg-000-th-en has the same text
    duplicate = items[1].model_copy(update={"id": "dup-en-th", "source": items[0].source})
    pool = held_out_pool([*items, duplicate], excluded)
    ids = {item.id for item in pool}
    assert "seg-000-en-th" not in ids
    assert "seg-000-th-en" not in ids
    assert "dup-en-th" not in ids
    assert "seg-001-en-th" in ids


def test_split_sizes_strata_and_disjointness() -> None:
    items = _items()
    m_items = nested_subsets(items, {"m": 120}, seed=3)["m"]
    sets = tuning_split(items, m_items, tuning=20, held_out=10, seed=5)
    tuning, held_out = sets[TUNING], sets[HELD_OUT]
    assert Counter(i.pair_label for i in tuning) == {"en->th": 20, "th->en": 20}
    assert Counter(i.pair_label for i in held_out) == {"en->th": 10, "th->en": 10}
    assert {i.id for i in tuning} <= {i.id for i in m_items}
    assert not {base_id(i.id) for i in held_out} & {base_id(i.id) for i in m_items}
    assert not _texts(held_out) & _texts(m_items)
    for chosen in (tuning, held_out):
        assert [i.id for i in chosen] == [i.id for i in items if i in chosen]  # test-set order
        for direction in ("en->th", "th->en"):
            part = [i for i in chosen if i.pair_label == direction]
            assert sum(bool(i.expected_terms) for i in part) / len(part) == pytest.approx(
                0.6, abs=0.1
            )


def test_same_seed_same_split_and_another_seed_differs() -> None:
    items = _items()
    m_items = nested_subsets(items, {"m": 120}, seed=3)["m"]

    def ids(seed: int) -> list[str]:
        sets = tuning_split(items, m_items, tuning=20, held_out=10, seed=seed)
        return [i.id for name in (TUNING, HELD_OUT) for i in sets[name]]

    assert ids(1) == ids(1)
    assert ids(1) != ids(2)


@pytest.mark.parametrize(("tuning", "held_out"), [(0, 10), (20, 0), (61, 10), (20, 100), (1, 10)])
def test_bad_sizes_are_refused(tuning: int, held_out: int) -> None:
    items = _items()
    m_items = nested_subsets(items, {"m": 120}, seed=3)["m"]
    with pytest.raises(ValueError):  # noqa: PT011 - each case has its own message
        tuning_split(items, m_items, tuning=tuning, held_out=held_out, seed=1)


def test_written_split_is_recognised_and_edits_are_flagged(tmp_path: Path) -> None:
    items = _items()
    m_items = nested_subsets(items, {"m": 120}, seed=3)["m"]
    test_set = tmp_path / "test_set.jsonl"
    test_set.write_text("".join(i.model_dump_json() + "\n" for i in items), encoding="utf-8")
    m_set = tmp_path / "test_set.m.jsonl"
    m_set.write_text("".join(i.model_dump_json() + "\n" for i in m_items), encoding="utf-8")

    tuning_path, held_out_path = write_split(test_set, m_set, tuning=20, held_out=10, seed=1)

    record = json.loads((tmp_path / SPLIT_NAME).read_text(encoding="utf-8"))
    assert record["sets"][TUNING]["ids"]["en->th"] == [
        i.id for i in load_dataset(tuning_path) if i.pair_label == "en->th"
    ]
    info = subset_info(held_out_path)
    assert info is not None
    assert (info["name"], info["split"], info["items"], info["of"]) == (HELD_OUT, True, 20, 200)
    assert info["matches_record"] is True
    assert "milestones" in info["note"]
    line = "".join(_subset_line(info))
    assert "Held-out set" in line
    assert "milestones" in line
    with pytest.raises(DocumentFeatureError):
        check_window_allowed(tuning_path, load_dataset(tuning_path))
    tuning_path.write_text(tuning_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    edited = subset_info(tuning_path)
    assert edited is not None
    assert edited["matches_record"] is False
    assert "split.json" in "".join(_subset_line(edited))


@pytest.mark.parametrize("folder", SPLIT_FOLDERS)
def test_published_split_matches_a_fresh_draw(folder: str) -> None:
    """The committed tuning and held-out sets are what `dataset split` generates."""
    dataset = PROJECT_ROOT / "data" / "public" / folder
    full = load_dataset(dataset / "test_set.jsonl")
    record = json.loads((dataset / SPLIT_NAME).read_text(encoding="utf-8"))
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
    m_set = dataset / record["drawn_from"][TUNING]["file"]
    expected = tuning_split(
        full,
        load_dataset(m_set),
        tuning=len(record["sets"][TUNING]["ids"]["en->th"]),
        held_out=len(record["sets"][HELD_OUT]["ids"]["en->th"]),
        seed=record["seed"],
        memory_hits=hits,
    )
    for name in (TUNING, HELD_OUT):
        entry = record["sets"][name]
        published = load_dataset(dataset / entry["file"])
        assert [i.id for i in published] == [i.id for i in expected[name]]
        assert [i for ids in entry["ids"].values() for i in ids] == [i.id for i in published]
        info = subset_info(dataset / entry["file"])
        assert info is not None
        assert info["matches_record"] is True


@pytest.mark.parametrize("folder", SPLIT_FOLDERS)
def test_published_held_out_shares_nothing_with_tuning_s_or_m(folder: str) -> None:
    dataset = PROJECT_ROOT / "data" / "public" / folder
    tuning = load_dataset(dataset / "test_set.tuning.jsonl")
    held_out = load_dataset(dataset / "test_set.held_out.jsonl")
    assert Counter(i.pair_label for i in tuning) == {"en->th": 50, "th->en": 50}
    assert Counter(i.pair_label for i in held_out) == {"en->th": 25, "th->en": 25}
    for name in ("test_set.s.jsonl", "test_set.m.jsonl", "test_set.tuning.jsonl"):
        other = load_dataset(dataset / name)
        assert not {i.id for i in held_out} & {i.id for i in other}, name
        assert not {base_id(i.id) for i in held_out} & {base_id(i.id) for i in other}, name
        assert not _texts(held_out) & _texts(other), name
    assert {i.id for i in tuning} <= {i.id for i in load_dataset(dataset / "test_set.m.jsonl")}


def test_split_command_needs_the_m_subset(tmp_path: Path) -> None:
    test_set = tmp_path / "test_set.jsonl"
    test_set.write_text(_items()[0].model_dump_json() + "\n", encoding="utf-8")
    result = CliRunner().invoke(cli.app, ["dataset", "split", str(test_set)])
    assert result.exit_code != 0
    assert "dataset subset" in result.output
