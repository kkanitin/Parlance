"""Genre conventions in translationese packs (PAR-234): the schema, choosing an entry by the
document's genre and what it falls back to, the leakage checks, and the Thai entries."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.eval.dataset import load_dataset
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import Mode, NaturalizeReport, TranslationRequest, TranslationResult
from parlance.naturalize.meaning import MeaningChecker
from parlance.naturalize.rewriter import Rewriter
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.profiles.translationese import (
    GenreEntry,
    TranslationesePack,
    TranslationesePackError,
    load_pack,
    parse_pack,
    repeats,
)
from parlance.prompt_template import PromptBuilder
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatModel
from tests.eval_runs import SMOKE, eval_run
from tests.fakes import FakeChatModel, ScriptedChatModel

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = ROOT / "src" / "parlance" / "prompts"
PUBLIC_DATA = ROOT / "data" / "public"
TH = get_profile("th")
EN = get_profile("en")


def _example(text: str, domain: str = "insurance") -> dict[str, str]:
    return {
        "domain": domain,
        "genre": "a kind of text",
        "text": text,
        "source": "a source",
        "url": "https://example.org/",
        "retrieved": "2026-12-23",
        "licence": "free to use",
    }


OLD_PACK: dict[str, Any] = {
    "language": "xx",
    "version": 1,
    "review": {"status": "unreviewed"},
    "patterns": [
        {
            "id": "one",
            "category": "calques",
            "avoid": "a",
            "prefer": "b",
            "examples": [{"before": "a", "after": "b"}],
        }
    ],
    "native_examples": [_example("the policy excerpt")],
}
LEGISLATION: dict[str, Any] = {
    "set_phrases": [
        {"replaces": "as the case may be", "phrase": "whichever applies", "found_in": "an Act"}
    ],
    "digits": "٠١٢٣٤٥٦٧٨٩",
    "list_item_end": "",
    "native_examples": [
        _example("a general statute excerpt", domain="general"),
        _example("an insurance statute excerpt"),
    ],
}


def _pack(**changes: Any) -> TranslationesePack:
    return parse_pack(json.dumps({**OLD_PACK, **changes}), "xx")


def _shipped_thai() -> TranslationesePack:
    pack = load_pack("th")
    assert pack is not None
    return pack


TH_PACK = _shipped_thai()


# --- Schema -----------------------------------------------------------------------------


def test_a_pack_from_before_genres_loads_and_keeps_its_id() -> None:
    pack = _pack()
    assert pack.genres == {}
    # Computed at 98f2c81, before genre entries existed: ids in earlier results still match.
    assert pack.pack_id == "xx.v1@4d1d017d"
    assert pack.info()["genres"] == []


def test_a_genre_entry_changes_the_pack_id_and_is_listed() -> None:
    pack = _pack(genres={"legislation": LEGISLATION, "general_prose": {}})
    assert pack.pack_id != _pack().pack_id
    assert pack.info()["genres"] == ["general_prose", "legislation"]


@pytest.mark.parametrize(
    ("genres", "message"),
    [
        ({"Statute law": {}}, "genre key 'Statute law'"),
        ({"legislation": {"digits": "123"}}, "ten digits"),
        ({"legislation": {"digits": "1234567890"}}, "ten digits"),  # not in order
        ({"legislation": {"digits": "abcdefghij"}}, "ten digits"),
        ({"legislation": {"set_phrases": [{"replaces": "x", "phrase": "y"}]}}, "found_in"),
        ({"legislation": {"numerals": "thai"}}, "numerals"),
    ],
)
def test_a_broken_genre_entry_is_refused(genres: dict[str, Any], message: str) -> None:
    with pytest.raises(TranslationesePackError, match=message):
        _pack(genres=genres)


def test_an_entry_renders_the_conventions_it_has() -> None:
    assert GenreEntry.model_validate(LEGISLATION).render().splitlines() == [
        '- For "as the case may be", write "whichever applies"',
        "- Write numbers with the digits ٠١٢٣٤٥٦٧٨٩",
        "- End a list item with no punctuation",
    ]
    assert GenreEntry(list_item_end=";").render() == '- End a list item with ";"'
    assert GenreEntry().render() == ""


# --- Choosing the excerpt ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("domain", "genre", "expected"),
    [
        ("insurance", "legislation", "an insurance statute excerpt"),  # the domain's own first
        ("software-docs", "legislation", "a general statute excerpt"),  # else the first
        (None, "legislation", "a general statute excerpt"),
        ("insurance", "poetry", None),  # no entry: never another genre's excerpt
        ("insurance", None, "the policy excerpt"),  # no genre: by domain, as before
        ("software-docs", None, None),
        (None, None, None),
    ],
)
def test_the_excerpt_is_chosen_by_genre_then_domain(
    domain: str | None, genre: str | None, expected: str | None
) -> None:
    example = _pack(genres={"legislation": LEGISLATION}).native_example_for(domain, genre)
    assert (example.text if example else None) == expected


def test_an_excerpt_that_repeats_an_excluded_text_is_passed_over() -> None:
    pack = _pack(genres={"legislation": LEGISLATION})
    item = "Section 1 An  insurance statute\nexcerpt and more"  # case and spacing differ

    def chosen(*exclude: str) -> str | None:
        example = pack.native_example_for("insurance", "legislation", profile=EN, exclude=exclude)
        return example.text if example else None

    assert chosen("something else") == "an insurance statute excerpt"
    assert chosen(item) == "a general statute excerpt"
    assert chosen(item, "a general statute excerpt") is None


def test_repeats_needs_forty_characters_in_a_row_or_the_whole_excerpt() -> None:
    excerpt = "".join(chr(ord("a") + i % 26) + str(i) for i in range(40))
    assert repeats(excerpt, "x" + excerpt[10:50] + "x", EN)
    assert not repeats(excerpt, "x" + excerpt[10:49] + "x", EN)
    assert repeats("short one", "this is a short one here", EN)
    assert not repeats(excerpt, excerpt[:12], EN)  # a two-word item inside the excerpt


# --- The Thai entries ---------------------------------------------------------------------


def test_the_thai_pack_has_legislation_and_general_prose_and_is_unreviewed() -> None:
    assert set(TH_PACK.genres) == {"legislation", "general_prose"}
    assert TH_PACK.review.status == "unreviewed"
    legislation, prose = TH_PACK.genres["legislation"], TH_PACK.genres["general_prose"]
    assert (legislation.digits, legislation.list_item_end) == ("๐๑๒๓๔๕๖๗๘๙", "")
    assert (prose.digits, prose.list_item_end) == ("0123456789", None)
    assert len(legislation.set_phrases) >= 8
    assert all("Non-Life Insurance Act" in p.found_in for p in legislation.set_phrases)


@pytest.mark.parametrize("genre", sorted(TH_PACK.genres))
def test_thai_excerpts_follow_their_genres_own_conventions(genre: str) -> None:
    entry = TH_PACK.genres[genre]
    assert len(entry.native_examples) >= 3
    assert entry.digits is not None
    for example in entry.native_examples:
        digits = {c for c in example.text if c.isdigit()}
        assert digits <= set(entry.digits), example.text
        assert ";" not in example.text


def test_no_thai_excerpt_repeats_a_public_data_set() -> None:
    corpus = " ".join(
        path.read_text(encoding="utf-8")
        for path in sorted(PUBLIC_DATA.rglob("*"))
        if path.suffix in {".jsonl", ".json", ".csv"}
    )
    reference = next(
        item.reference
        for item in load_dataset(PUBLIC_DATA / "v0.3" / "test_set.tuning.jsonl")
        if item.target_lang == "th" and len(item.reference) > 100 and '"' not in item.reference
    )
    assert repeats(reference, corpus, TH)  # the check can see a test item
    examples = [e for entry in TH_PACK.genres.values() for e in entry.native_examples]
    for example in [*TH_PACK.native_examples, *examples]:
        assert not repeats(example.text, corpus, TH), example.text


# --- In the pipeline ----------------------------------------------------------------------


def _translate(
    chat: ChatModel,
    features: list[str],
    *,
    source: str = "en",
    target: str = "th",
    meaning_checker: MeaningChecker | None = None,
    **fields: Any,
) -> TranslationResult:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
        rewriter=Rewriter(PROMPTS_DIR),
        meaning_checker=meaning_checker,
    )
    return pipeline.translate(
        TranslationRequest(
            text="Read your policy.",
            source_lang=source,
            target_lang=target,
            mode=Mode.GLOSSARY,
            features=features,
            **fields,
        )
    )


def _rewrite(features: list[str], **fields: Any) -> tuple[str, NaturalizeReport]:
    """The rewrite call's system message and the naturalize report."""
    chat = FakeChatModel(reply=lambda text: text)
    result = _translate(chat, features, **fields)
    [_, (system, _)] = chat.prompts
    assert result.naturalize is not None
    return system, result.naturalize


PACKED = ["glossary", "naturalize", "language_pack"]


def test_the_genres_excerpt_replaces_the_domains() -> None:
    by_domain, plain = _rewrite(PACKED)
    system, report = _rewrite(PACKED, genre=" legislation ")
    policy = TH_PACK.native_examples[0].text
    statute = TH_PACK.genres["legislation"].native_examples[0].text
    assert policy in by_domain
    assert plain.genre is None
    # The genre line names the excerpt's genre; nothing else in the prompt moves.
    assert system == by_domain.replace(policy, statute).replace(
        "Genre: insurance", "Genre: legislation"
    )
    assert (report.genre, report.native_example) == ("legislation", True)


def test_a_genre_with_no_entry_gets_the_patterns_and_no_excerpt() -> None:
    system, report = _rewrite(PACKED, genre="poetry")
    assert TH_PACK.render() in system
    assert "<<<" not in system
    assert (report.genre, report.native_example) == (None, False)


def test_a_genre_changes_nothing_without_the_language_pack_feature() -> None:
    without, _ = _rewrite(["glossary", "naturalize"])
    system, report = _rewrite(["glossary", "naturalize"], genre="legislation")
    assert system == without
    assert report.genre is None


def test_a_target_with_no_pack_is_told_the_genre_only() -> None:
    without, _ = _rewrite(PACKED, source="th", target="en")
    system, report = _rewrite(PACKED, genre="legislation", source="th", target="en")
    assert system == without.replace("Genre: insurance", "Genre: legislation")
    assert report.genre is None


GENRE_LINES = [
    ({"genre": "general_prose"}, "Genre: general prose"),  # not the default domain
    ({"genre": "general_prose", "domain": ""}, "Genre: general prose"),
    ({"genre": "poetry"}, "Genre: poetry"),  # no entry, but still what the caller said
    ({"genre": "legislation", "document_summary": "A tax act."}, "Genre: A tax act."),
    ({}, "Genre: insurance"),
]


@pytest.mark.parametrize(("fields", "line"), GENRE_LINES)
def test_the_rewrite_and_the_meaning_check_are_told_the_named_genre(
    fields: dict[str, Any], line: str
) -> None:
    replies = iter(["[1] อ่านกรมธรรม์ของท่าน", "[1] โปรดอ่านกรมธรรม์ของท่าน", "[1] same"])
    chat = ScriptedChatModel(lambda user: next(replies))  # the draft, the rewrite, the check
    _translate(chat, PACKED, meaning_checker=MeaningChecker(PROMPTS_DIR), **fields)
    [_, (rewrite, _), (meaning, _)] = chat.prompts
    for system in (rewrite, meaning):
        assert [x for x in system.splitlines() if x.startswith("Genre: ")] == [line]


@pytest.mark.parametrize(
    ("features", "fields", "expected"),
    [
        (PACKED, {"genre": "legislation"}, []),
        (PACKED, {}, []),
        (PACKED, {"genre": "poetry"}, ["no 'poetry' genre entry for th"]),
        (
            PACKED,
            {"genre": "legislation", "source": "th", "target": "en"},
            ["no 'legislation' genre entry for en"],
        ),
        (["glossary"], {"genre": "legislation"}, ["changes nothing without the language_pack"]),
    ],
)
def test_the_result_warns_when_the_genre_has_no_effect(
    features: list[str], fields: dict[str, Any], expected: list[str]
) -> None:
    result = _translate(FakeChatModel(reply=lambda text: text), features, **fields)
    warnings = [w for w in result.warnings if "genre" in w]
    assert len(warnings) == len(expected)
    assert all(part in warning for part, warning in zip(expected, warnings, strict=True))


@pytest.mark.parametrize("genre", ["Legislation", "Statute law", "legislation\nx", "a" * 65])
def test_a_request_refuses_a_genre_that_cannot_be_a_key(genre: str) -> None:
    with pytest.raises(ValidationError, match="genre"):
        TranslationRequest(text="x", source_lang="en", target_lang="th", genre=genre)


@pytest.mark.parametrize("genre", [None, "", "  "])
def test_a_blank_genre_is_not_said(genre: str | None) -> None:
    request = TranslationRequest(text="x", source_lang="en", target_lang="th", genre=genre)
    assert request.genre is None


def test_an_item_that_is_in_an_excerpt_is_not_shown_it() -> None:
    first, second = TH_PACK.genres["legislation"].native_examples[:2]
    system, report = _rewrite(PACKED, genre="legislation", memory_exclude=["Read.", first.text])
    assert first.text not in system
    assert second.text in system
    assert report.native_example


# --- The commands -------------------------------------------------------------------------


def test_eval_sends_the_genre_and_records_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = FakeChatModel()
    extra = ("--features", ",".join(PACKED), "--genre", "legislation")
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain", extra=extra, chat=chat)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["genre"] == "legislation"
    assert manifest["naturalize"]["packs"]["th"]["genres"] == ["general_prose", "legislation"]
    statute = TH_PACK.genres["legislation"].native_examples[0].text
    assert any(statute in system for system, _ in chat.prompts)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--genre", "legislation"], "language_pack"),  # would be recorded and never used
        (["--features", ",".join(PACKED), "--genre", "Statute law"], "not a genre key"),
    ],
)
def test_eval_refuses_a_genre_it_cannot_use(options: list[str], message: str) -> None:
    result = CliRunner().invoke(cli.app, ["eval", "--set", str(SMOKE), *options])
    assert result.exit_code == 2
    assert message in result.output


def test_translate_prints_the_genre_warning_once(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings.model_validate({"embedder": "hashing"})
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    glossary = str(ROOT / "data" / "glossary.csv")
    command = ["translate", "Read your policy.", "--glossary-csv", glossary]
    result = CliRunner().invoke(cli.app, [*command, "--genre", "legislation"])
    assert result.exit_code == 0, result.output
    assert result.output.count("changes nothing without the language_pack") == 1


@pytest.mark.parametrize(
    ("options", "note"),
    [
        (["--genre", "legislation"], "changes nothing without the language_pack"),
        (["--genre", "poetry", "--features", ",".join(PACKED)], "no 'poetry' genre entry for th"),
    ],
)
def test_translate_warns_when_the_genre_has_no_effect(options: list[str], note: str) -> None:
    glossary = str(ROOT / "data" / "glossary.csv")
    command = ["translate", "Read your policy.", "--dry-run", "--glossary-csv", glossary]
    result = CliRunner().invoke(cli.app, [*command, *options])
    assert result.exit_code == 0, result.output
    assert note in result.output
