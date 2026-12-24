"""The naturalize meaning check (PAR-237): a source-aware check on each accepted rewrite."""

import re
from pathlib import Path
from typing import Any

import pytest

from parlance.errors import ModelCallError
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest, Usage
from parlance.naturalize.meaning import (
    GAP,
    MEANING_CHECK_ERROR,
    MEANING_CHECK_FAILED_WARNING,
    MEANING_CHECK_NUMBERING_WARNING,
    MEANING_NEIGHBOUR,
    MeaningChecker,
    MeaningItem,
    MeaningVerdict,
    format_items,
    parse_verdicts,
    with_neighbours,
)
from parlance.naturalize.rewriter import Rewriter
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.profiles.registry import available_languages
from parlance.prompt_template import PromptBuilder, PromptTemplate
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel, ScriptedChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
TEMPLATE = PROMPTS_DIR / "meaning_check.v1.md"
EN, TH = get_profile("en"), get_profile("th")
ITEM = MeaningItem(0, "The company is jointly liable.", "draft text", "rewrite text")


class RateLimitError(Exception):
    """HTTP 429, as LiteLLM's, which `is_rate_limit` recognises."""

    status_code = 429


class Failing:
    name = "fake/failing"

    def __init__(self, error: Exception) -> None:
        self.error = error

    def complete(self, system: str, user: str) -> ChatCompletion:
        raise self.error


def _check(reply: str, items: list[MeaningItem] | None = None, **options: Any) -> Any:
    chat = ScriptedChatModel(reply)
    result = MeaningChecker(PROMPTS_DIR).check(
        chat,
        [ITEM] if items is None else items,
        EN,
        TH,
        source_locale="en-GB",
        target_locale="th-TH",
        **options,
    )
    return result, chat


# --- The prompt -------------------------------------------------------------------------


def test_the_prompt_names_no_language_and_uses_only_latin_script() -> None:
    raw = TEMPLATE.read_text(encoding="utf-8")
    for name in {get_profile(code).name for code in available_languages()}:
        assert not re.search(rf"\b{name}\b", raw, re.IGNORECASE), name
    assert all(ord(ch) < 0x250 for ch in raw if ch.isalpha()), "a non-Latin letter"
    assert set(PromptTemplate(TEMPLATE).sections) == {"system", "user", "genre"}


def test_the_prompt_shows_source_draft_and_rewrite_with_languages_and_genre() -> None:
    _, chat = _check("[1] same", genre="insurance legislation")
    system, user = chat.prompts[0]
    assert "English (en-GB)" in system
    assert "Thai (th-TH)" in system
    assert "Genre: insurance legislation" in system
    assert "Source: The company is jointly liable." in user
    assert "Draft: draft text" in user
    assert "Rewrite: rewrite text" in user


def test_the_system_message_does_not_depend_on_the_items() -> None:
    _, one = _check("[1] same")
    other = MeaningItem(3, "Another source.", "another draft", "another rewrite")
    _, two = _check("[1] same", items=[other])
    assert one.prompts[0][0] == two.prompts[0][0]


def test_a_gap_is_marked_between_items_that_are_not_neighbours() -> None:
    items = [
        MeaningItem(0, "a", "b", "c"),
        MeaningItem(1, "d", "e", "f"),
        MeaningItem(4, "g", "h", "i"),
    ]
    text = format_items(items)
    assert text.count(GAP) == 1
    assert text.index("[2]") < text.index(GAP) < text.index("[3]")


# --- Parsing the answer -----------------------------------------------------------------


def test_each_verdict_kind_is_read_with_its_note() -> None:
    answer = "[1] same\n[2] added: an exception\n[3] Dropped - a party\n[4] **changed**: scope"
    verdicts = parse_verdicts(answer, 4)
    assert verdicts == [
        MeaningVerdict(),
        MeaningVerdict(reason="meaning:added", note="an exception"),
        MeaningVerdict(reason="meaning:dropped", note="a party"),
        MeaningVerdict(reason="meaning:changed", note="scope"),
    ]
    assert verdicts[0].kept
    assert not verdicts[1].kept


def test_the_last_line_for_a_number_counts() -> None:
    answer = (
        "[1] changed: x\n\nOn reflection that is the same meaning.\n\n[1] same\n[2] same\n"
        "[2] dropped: y"
    )
    assert parse_verdicts(answer, 2) == [
        MeaningVerdict(),
        MeaningVerdict(reason="meaning:dropped", note="y"),
    ]


def test_same_with_more_after_it_fails_closed() -> None:
    # A hedged "same" names a difference: it must not keep the rewrite.
    answer = "[1] Same, except the rewrite drops 'severally'\n[2] same.\n[3] **SAME**"
    assert parse_verdicts(answer, 3) == [
        MeaningVerdict(reason=MEANING_CHECK_ERROR),
        MeaningVerdict(),
        MeaningVerdict(),
    ]


def test_trailing_prose_after_the_last_same_fails_that_item() -> None:
    # The prose joins the last numbered line, so that "same" is no longer clean. Item 1
    # parses as same; `with_neighbours` rejects it too when the segments are neighbours.
    answer = "[1] same\n[2] same\n\nNote: on item 1 the rewrite adds 'severally'."
    assert parse_verdicts(answer, 2) == [
        MeaningVerdict(),
        MeaningVerdict(reason=MEANING_CHECK_ERROR),
    ]


def test_an_unreadable_line_fails_only_its_own_item() -> None:
    verdicts = parse_verdicts("[1] same\n[2] maybe", 2)
    assert verdicts == [MeaningVerdict(), MeaningVerdict(reason=MEANING_CHECK_ERROR)]


def test_broken_numbering_is_none() -> None:
    assert parse_verdicts("[1] same", 2) is None
    assert parse_verdicts("same", 1) is None


# --- The call ---------------------------------------------------------------------------


def test_no_items_make_no_call() -> None:
    result, chat = _check("[1] same", items=[])
    assert chat.prompts == []
    assert result.verdicts == []
    assert result.model is None


def test_broken_numbering_fails_every_item_closed() -> None:
    items = [ITEM, MeaningItem(1, "s", "d", "r")]
    result, _ = _check("[1] same", items=items)
    assert [v.reason for v in result.verdicts] == [MEANING_CHECK_ERROR] * 2
    assert result.warnings == [MEANING_CHECK_NUMBERING_WARNING]
    assert result.usage.cost_usd == pytest.approx(0.003)  # the call was still paid for


def test_a_failed_call_fails_every_item_closed_without_quoting_the_error() -> None:
    result = MeaningChecker(PROMPTS_DIR).check(
        Failing(ValueError("secret text")), [ITEM], EN, TH, source_locale="", target_locale=""
    )
    assert [v.reason for v in result.verdicts] == [MEANING_CHECK_ERROR]
    assert result.warnings == [MEANING_CHECK_FAILED_WARNING.format(error="ValueError")]


def test_a_rate_limit_is_raised() -> None:
    with pytest.raises(RateLimitError):
        MeaningChecker(PROMPTS_DIR).check(
            Failing(RateLimitError()), [ITEM], EN, TH, source_locale="", target_locale=""
        )


# --- Neighbours -------------------------------------------------------------------------


def test_a_rejection_spreads_over_its_run_of_neighbours_only() -> None:
    reasons = {0: None, 1: "meaning:added", 2: None, 4: None, 6: None, 7: MEANING_CHECK_ERROR}
    assert with_neighbours(reasons) == {
        0: MEANING_NEIGHBOUR,
        1: "meaning:added",
        2: MEANING_NEIGHBOUR,
        4: None,  # not next to a rejected segment
        6: MEANING_NEIGHBOUR,
        7: MEANING_CHECK_ERROR,
    }
    assert with_neighbours({0: None, 1: None}) == {0: None, 1: None}
    assert with_neighbours({}) == {}


# --- In the pipeline --------------------------------------------------------------------

TEXT = "Read your policy. Pay the premium."
DRAFTS = {"Read your policy.": "อ่านกรมธรรม์ของท่าน", "Pay the premium.": "ชำระเบี้ยประกันภัย"}
REWRITES = {
    "อ่านกรมธรรม์ของท่าน": "โปรดอ่านกรมธรรม์ของท่าน",
    "ชำระเบี้ยประกันภัย": "โปรดชำระเบี้ยประกันภัย",
}
TERM = GlossaryTerm(
    term_id="premium",
    source_lang="en",
    target_lang="th",
    domain="insurance",
    source_term="premium",
    target_term="เบี้ยประกันภัย",
)


def _writer(rewrites: dict[str, str] | None = None) -> FakeChatModel:
    """Drafts on the first call, then rewrites each draft with ``rewrites``."""
    table = REWRITES if rewrites is None else rewrites
    return FakeChatModel(reply=lambda text: DRAFTS.get(text, table.get(text, text)))


def _pipeline(
    checker_chat: Any = None, writer: FakeChatModel | None = None, **options: Any
) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([TERM, *reverse_terms([TERM])]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=writer or _writer(),
        rewriter=Rewriter(PROMPTS_DIR),
        meaning_checker=MeaningChecker(PROMPTS_DIR),
        meaning_chat_model=checker_chat,
        **options,
    )


def _request(**fields: Any) -> TranslationRequest:
    return TranslationRequest(
        text=TEXT,
        source_lang="en",
        target_lang="th",
        mode=Mode.GLOSSARY,
        features=["glossary", "naturalize"],
        domain="insurance",
        **fields,
    )


def test_kept_rewrites_pass_the_check_and_its_cost_is_counted() -> None:
    checker = ScriptedChatModel("[1] same\n[2] same")
    result = _pipeline(checker).translate(_request())
    report = result.naturalize
    assert report is not None
    assert result.text == "โปรดอ่านกรมธรรม์ของท่าน โปรดชำระเบี้ยประกันภัย"
    assert (report.accepted, report.rejected, report.meaning_checked) == (2, 0, 2)
    assert report.meaning_check is not None
    assert report.meaning_check.startswith("meaning_check")
    assert report.meaning_usage.cost_usd == pytest.approx(0.003)
    # draft + rewrite (FakeChatModel, 0.001 each) + the check (ScriptedChatModel, 0.003)
    assert result.usage.cost_usd == pytest.approx(0.005)
    system, user = checker.prompts[0]
    assert "Genre: insurance" in system
    assert "Source: Read your policy." in user
    assert "Draft: อ่านกรมธรรม์ของท่าน" in user
    assert "Rewrite: โปรดอ่านกรมธรรม์ของท่าน" in user
    assert result.timings is not None
    assert result.timings.model_calls == 3


def test_a_flagged_rewrite_keeps_its_draft_and_takes_its_neighbour_with_it() -> None:
    checker = ScriptedChatModel("[1] same\n[2] added: an obligation")
    result = _pipeline(checker).translate(_request())
    report = result.naturalize
    assert report is not None
    assert result.text == "อ่านกรมธรรม์ของท่าน ชำระเบี้ยประกันภัย"  # both drafts
    assert (report.accepted, report.rejected) == (0, 2)
    assert report.rejection_reasons == {"meaning:added": 1, MEANING_NEIGHBOUR: 1}
    assert [(s.index, s.accepted, s.reasons) for s in report.segments] == [
        (0, False, [MEANING_NEIGHBOUR]),
        (1, False, ["meaning:added"]),
    ]


def test_only_the_rewrites_the_guard_accepted_are_checked() -> None:
    checker = ScriptedChatModel("[1] same")
    # Only the first draft is rewritten; the second comes back unchanged.
    writer = _writer({"อ่านกรมธรรม์ของท่าน": "โปรดอ่านกรมธรรม์ของท่าน"})
    result = _pipeline(checker, writer).translate(_request())
    assert result.naturalize is not None
    assert result.naturalize.meaning_checked == 1
    assert "Pay the premium." not in checker.prompts[0][1]


def test_no_accepted_rewrite_means_no_check_call() -> None:
    checker = ScriptedChatModel("[1] same")
    result = _pipeline(checker, _writer({})).translate(_request())
    assert checker.prompts == []
    assert result.naturalize is not None
    assert result.naturalize.meaning_check is None


def test_an_unusable_answer_keeps_every_draft_with_a_warning() -> None:
    result = _pipeline(ScriptedChatModel("Looks fine.")).translate(_request())
    report = result.naturalize
    assert report is not None
    assert report.accepted == 0
    assert report.rejection_reasons == {MEANING_CHECK_ERROR: 2}
    assert MEANING_CHECK_NUMBERING_WARNING in result.warnings


def test_a_rate_limit_keeps_the_drafts_or_is_raised_for_the_eval() -> None:
    result = _pipeline(Failing(RateLimitError())).translate(_request())
    assert result.naturalize is not None
    assert result.naturalize.accepted == 0
    assert MEANING_CHECK_FAILED_WARNING.format(error="RateLimitError") in result.warnings
    with pytest.raises(ModelCallError):
        _pipeline(Failing(RateLimitError()), naturalize_raises_rate_limits=True).translate(
            _request()
        )


def test_without_a_meaning_model_the_request_model_checks() -> None:
    writer = _writer()
    pipeline = _pipeline(None, writer)
    info = pipeline.naturalize_info
    assert info is not None
    assert info["meaning_check_model"] == "translator"
    assert info["meaning_check"].startswith("meaning_check.v1@")
    pipeline.translate(_request())
    assert len(writer.prompts) == 3  # draft, rewrite, check
    assert "Source: Read your policy." in writer.prompts[2][1]


def test_the_manifest_names_a_separate_meaning_model() -> None:
    info = _pipeline(ScriptedChatModel("", name="fake/checker")).naturalize_info
    assert info is not None
    assert info["meaning_check_model"] == "fake/checker"


def test_usage_is_unchanged_when_nothing_is_checked() -> None:
    result = _pipeline(ScriptedChatModel("[1] same"), _writer({})).translate(_request())
    assert result.naturalize is not None
    assert result.naturalize.meaning_usage == Usage()


# --- What the check changed (PAR-239) ---------------------------------------------------


def test_the_report_keeps_the_text_as_it_would_be_without_the_check() -> None:
    result = _pipeline(ScriptedChatModel("[1] same\n[2] added: x")).translate(_request())
    assert result.naturalize is not None
    assert result.text == result.naturalize.draft  # both rewrites rejected
    assert result.naturalize.unchecked == "โปรดอ่านกรมธรรม์ของท่าน โปรดชำระเบี้ยประกันภัย"


def test_the_unchecked_text_leaves_out_what_the_guard_rejected() -> None:
    writer = _writer(REWRITES | {"ชำระเบี้ยประกันภัย": "โปรดชำระเงิน"})  # the term is lost
    result = _pipeline(ScriptedChatModel("[1] changed: x"), writer).translate(_request())
    assert result.naturalize is not None
    assert result.naturalize.unchecked == "โปรดอ่านกรมธรรม์ของท่าน ชำระเบี้ยประกันภัย"


def test_there_is_no_unchecked_text_when_the_check_did_not_run() -> None:
    result = _pipeline(ScriptedChatModel("[1] same"), _writer({})).translate(_request())
    assert result.naturalize is not None
    assert result.naturalize.unchecked is None
