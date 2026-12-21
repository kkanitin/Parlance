"""Round-trip test sets (PAR-218): native text forward, then back with the native reference."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import PROJECT_ROOT
from parlance.corpus.round_trip import (
    NativeArticle,
    NativeSet,
    NativeSong,
    RoundTripError,
    back_items,
    forward_items,
    load_native,
)
from parlance.eval.dataset import load_dataset
from parlance.eval.runner import ItemResult
from tests.eval_runs import eval_run

LYRICS = PROJECT_ROOT / "data" / "public" / "lyrics-native-v0.1"
GENERAL_THAI = PROJECT_ROOT / "data" / "public" / "th-native-general-v0.1"


def _song(song_id: str, lang: str, stanzas: list[str]) -> NativeSong:
    return NativeSong(
        id=song_id,
        lang=lang,
        title=song_id,
        lyricist="Traditional",
        public_domain_reason="traditional",
        source_url="https://example.org",
        source_licence_note="public domain",
        stanzas=stanzas,
    )


def _native() -> NativeSet:
    return NativeSet(
        dataset="test-lyrics",
        version="0.1",
        domain="song-lyrics",
        languages=("en", "th"),
        songs=[
            _song("en-one", "en", ["First verse\nline two", "Second verse"]),
            _song("th-one", "th", ["บทที่หนึ่ง"]),
        ],
    )


def test_forward_items_go_into_the_other_language_with_the_previous_stanza() -> None:
    items = forward_items(_native())
    assert [i.id for i in items] == ["en-one-s1-fwd", "en-one-s2-fwd", "th-one-s1-fwd"]
    assert [i.pair_label for i in items] == ["en->th", "en->th", "th->en"]
    assert items[1].context_before == "First verse\nline two"
    assert items[0].context_before == ""
    assert {i.reference for i in items} == {""}  # translated, never scored
    assert {i.doc_id for i in items} == {"en-one", "th-one"}


def _article(article_id: str, paragraphs: list[str]) -> NativeArticle:
    return NativeArticle(
        id=article_id,
        lang="th",
        title=article_id,
        source_url="https://th.wikipedia.org/w/index.php?oldid=1",
        revision_id=1,
        retrieved="2026-12-21",
        licence="CC BY-SA 4.0",
        licence_url="https://creativecommons.org/licenses/by-sa/4.0/",
        attribution="Wikipedia contributors",
        written_natively="no English article",
        paragraphs=paragraphs,
    )


def test_articles_go_forward_paragraph_by_paragraph_with_no_context() -> None:
    native = NativeSet(
        dataset="test-articles",
        version="0.1",
        domain="general",
        languages=("en", "th"),
        articles=[_article("th-a", ["ย่อหน้าแรก", "ย่อหน้าที่สอง"]), _article("th-b", ["อีกเรื่อง"])],
    )
    items = forward_items(native)
    assert [i.id for i in items] == ["th-a-p1-fwd", "th-a-p2-fwd", "th-b-p1-fwd"]
    assert {i.pair_label for i in items} == {"th->en"}
    # Paragraphs are a sample, not consecutive: the one before is no context for the next.
    assert {i.context_before for i in items} == {""}
    back = back_items(items, [_result(i.id, f"out:{i.id}") for i in items], "plain")
    assert [i.id for i in back] == ["th-a-p1-back", "th-a-p2-back", "th-b-p1-back"]
    assert [i.reference for i in back] == ["ย่อหน้าแรก", "ย่อหน้าที่สอง", "อีกเรื่อง"]
    assert {i.context_before for i in back} == {""}


def test_a_native_set_holds_songs_or_articles_not_both_or_neither() -> None:
    fields = {"dataset": "x", "version": "0.1", "domain": "general", "languages": ("en", "th")}
    with pytest.raises(ValueError, match="songs or articles"):
        NativeSet.model_validate(fields)
    with pytest.raises(ValueError, match="songs or articles"):
        NativeSet.model_validate(
            {**fields, "songs": _native().songs, "articles": [_article("th-a", ["x"])]}
        )


def _result(item_id: str, hypothesis: str | None, mode: str = "plain") -> ItemResult:
    return ItemResult.model_validate(
        {
            "item_id": item_id,
            "mode": mode,
            "pair": "x->y",
            "doc_id": "d",
            "origin": "public",
            "source": "s",
            "reference": "",
            "hypothesis": hypothesis,
            "expected_terms": {},
            "result": None,
        }
    )


def test_back_items_take_the_outputs_as_sources_and_the_native_text_as_reference() -> None:
    forward = forward_items(_native())
    results = [_result(i.id, f"out:{i.id}") for i in forward]
    results.append(_result(forward[0].id, "another variant", mode="glossary"))
    back = back_items(forward, results, "plain")
    assert [i.id for i in back] == ["en-one-s1-back", "en-one-s2-back", "th-one-s1-back"]
    assert [i.pair_label for i in back] == ["th->en", "th->en", "en->th"]
    assert back[0].source == "out:en-one-s1-fwd"
    assert back[0].reference == "First verse\nline two"
    assert back[1].context_before == "out:en-one-s1-fwd"
    assert back[2].context_before == ""


def test_a_forward_item_without_output_is_refused() -> None:
    forward = forward_items(_native())
    results = [_result(i.id, None if n == 1 else "out") for n, i in enumerate(forward)]
    with pytest.raises(RoundTripError, match="1 forward item"):
        back_items(forward, results, "plain")
    with pytest.raises(RoundTripError, match="no variant"):
        back_items(forward, results, "full")


def test_a_native_file_with_a_repeated_song_or_a_stray_language_is_refused(
    tmp_path: Path,
) -> None:
    native = _native()
    path = tmp_path / "lyrics.json"
    path.write_text(
        native.model_copy(update={"songs": native.songs * 2}).model_dump_json(), encoding="utf-8"
    )
    with pytest.raises(RoundTripError, match="repeat"):
        load_native(path)
    stray = native.model_copy(update={"songs": [_song("ja-one", "ja", ["x"])]})
    path.write_text(stray.model_dump_json(), encoding="utf-8")
    with pytest.raises(RoundTripError, match="not in the set"):
        load_native(path)


def test_the_commands_make_a_back_set_from_a_forward_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    native_path = tmp_path / "set" / "lyrics.json"
    native_path.parent.mkdir()
    native_path.write_text(_native().model_dump_json(), encoding="utf-8")
    made = CliRunner().invoke(cli.app, ["dataset", "round-trip-forward", str(native_path)])
    assert made.exit_code == 0, made.output
    forward_path = native_path.parent / "test_set.forward.jsonl"
    assert len(load_dataset(forward_path)) == 3

    run_dir = eval_run(
        tmp_path / "runs", monkeypatch, modes="plain", extra=("--set", str(forward_path))
    )
    back = CliRunner().invoke(
        cli.app, ["dataset", "round-trip-back", str(run_dir), "--variant", "plain"]
    )
    assert back.exit_code == 0, back.output
    items = load_dataset(native_path.parent / "test_set.back.jsonl")
    assert [i.reference for i in items] == ["First verse\nline two", "Second verse", "บทที่หนึ่ง"]
    outputs = {
        r.item_id: r.hypothesis
        for r in map(
            ItemResult.model_validate_json,
            (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines(),
        )
    }
    assert items[0].source == outputs["en-one-s1-fwd"]


@pytest.mark.parametrize(
    ("folder", "native_name"),
    [(LYRICS, "lyrics.json"), (GENERAL_THAI, "articles.json")],
    ids=["lyrics", "general-thai"],
)
def test_the_committed_round_trip_sets_match_a_fresh_build(folder: Path, native_name: str) -> None:
    native = load_native(folder / native_name)
    committed = load_dataset(folder / "test_set.forward.jsonl")
    assert committed == forward_items(native)
    letter = native.passage_letter
    passages = {
        f"{piece.id}-{letter}{n}": text
        for piece in native.pieces
        for n, text in enumerate(piece.passages, 1)
    }
    back_path = folder / "test_set.back.jsonl"
    if back_path.is_file():
        back = load_dataset(back_path)
        assert {i.id.removesuffix("-back"): i.reference for i in back} == passages
    manifest = json.loads((folder / native_name).read_text(encoding="utf-8"))
    assert manifest["review"] == "unreviewed"


def test_the_general_thai_set_carries_its_licence_evidence() -> None:
    native = load_native(GENERAL_THAI / "articles.json")
    assert {a.licence for a in native.articles} == {"CC BY-SA 4.0"}
    for article in native.articles:
        assert article.lang == "th"
        assert f"oldid={article.revision_id}" in article.source_url
        assert article.written_natively
        assert article.attribution
        assert all(150 <= len(p) <= 600 for p in article.paragraphs)


def test_a_back_set_is_refused_when_the_forward_set_changed_since_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    native_path = tmp_path / "set" / "lyrics.json"
    native_path.parent.mkdir()
    native_path.write_text(_native().model_dump_json(), encoding="utf-8")
    CliRunner().invoke(cli.app, ["dataset", "round-trip-forward", str(native_path)])
    forward_path = native_path.parent / "test_set.forward.jsonl"
    run_dir = eval_run(
        tmp_path / "runs", monkeypatch, modes="plain", extra=("--set", str(forward_path))
    )
    # A stanza edited and the forward set rebuilt: the ids stay, the text does not.
    edited = _native()
    edited.songs[0].stanzas[0] = "First verse, edited"
    native_path.write_text(edited.model_dump_json(), encoding="utf-8")
    CliRunner().invoke(cli.app, ["dataset", "round-trip-forward", str(native_path)])

    back = CliRunner().invoke(
        cli.app, ["dataset", "round-trip-back", str(run_dir), "--variant", "plain"]
    )
    assert back.exit_code == 2
    assert "sha256 differs" in back.output
    assert not (native_path.parent / "test_set.back.jsonl").exists()


def test_a_forward_run_with_a_broken_results_line_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    native_path = tmp_path / "set" / "lyrics.json"
    native_path.parent.mkdir()
    native_path.write_text(_native().model_dump_json(), encoding="utf-8")
    CliRunner().invoke(cli.app, ["dataset", "round-trip-forward", str(native_path)])
    forward_path = native_path.parent / "test_set.forward.jsonl"
    run_dir = eval_run(
        tmp_path / "runs", monkeypatch, modes="plain", extra=("--set", str(forward_path))
    )
    with (run_dir / "results.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("{not a result}\n")
    back = CliRunner().invoke(
        cli.app, ["dataset", "round-trip-back", str(run_dir), "--variant", "plain"]
    )
    assert back.exit_code == 1
    assert "not a result" in back.output
