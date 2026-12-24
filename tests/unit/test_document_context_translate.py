"""Whole-document translation with document-level context (PAR-174)."""

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from parlance import cli
from parlance.api.app import app, get_document_options, get_pipeline
from parlance.api.dependencies import DocumentOptions
from parlance.config import Settings
from parlance.documents import cli as documents_cli
from parlance.documents.service import DocumentLimits
from parlance.documents.translate import (
    DOCUMENT_CONTEXT_FAILED_WARNING,
    DocumentCancelledError,
    translate_document,
)
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest, Usage
from parlance.pipeline.modes import FEATURES
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.sources.base import Block, Document
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from parlance.ui.document import _with_document_context

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"
FULL = FEATURES[Mode.FULL].enabled
_LINE = re.compile(r"^\[(\d+)\] (.*)$", re.MULTILINE)

BLOCKS = [
    'Section 1 In this Policy, "Insured" means the person named in the Schedule.',
    "Section 2 The Insured must pay the premium.",
    "Section 3 The Insured may cancel the cover.",
    "Section 4 Claims are paid within 30 days.",
]


class _DocumentChat:
    """Answers summary, proposal and translation prompts; records what it was asked."""

    name = "fake/document"

    def __init__(self, fail_summary: Exception | None = None) -> None:
        self.summaries = 0
        self.proposals = 0
        self.translations: list[str] = []  # the user prompt of each translation call
        self._fail_summary = fail_summary

    def complete(self, system: str, user: str) -> ChatCompletion:
        if "write a short brief" in system:
            self.summaries += 1
            if self._fail_summary is not None:
                raise self._fail_summary
            text = "Purpose: a policy.\nParties: the Insured.\nRegister: formal."
        elif "A document defines the numbered terms" in system:
            self.proposals += 1
            text = "\n".join(f"[{n}] ผู้เอาประกัน" for n, _ in _LINE.findall(user))
        else:
            self.translations.append(user)
            text = "\n".join(f"[{n}] TH({t})" for n, t in _LINE.findall(user))
        return ChatCompletion(
            text=text,
            model=self.name,
            usage=Usage(input_tokens=10, output_tokens=5, cost_usd=0.001),
        )


class _RateLimitError(Exception):
    status_code = 429


def _pipeline(chat: _DocumentChat, terms: list[GlossaryTerm] | None = None) -> TranslationPipeline:
    terms = terms or []
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
    )


def _document() -> Document:
    return Document(blocks=[Block(kind="paragraph", text=t) for t in BLOCKS])


def _request(*features: str) -> TranslationRequest:
    return TranslationRequest(
        text="", source_lang="en", target_lang="th", features=[*FULL, *features]
    )


def test_summary_and_defined_terms_are_made_once_and_reach_every_block() -> None:
    chat = _DocumentChat()
    result = translate_document(
        _pipeline(chat), _document(), _request("summary", "defined_terms"), concurrency=4
    )
    assert chat.summaries == 1
    assert chat.proposals == 1
    assert len(chat.translations) == len(BLOCKS)
    for user in chat.translations:
        assert "[1]" in user
    report = result.report
    # 4 blocks + summary + proposal, 10 input tokens each.
    assert report.usage.input_tokens == 6 * 10
    assert report.prompt_version is not None
    assert report.prompt_version.startswith("translate.v2@")
    assert report.document_warnings == []


def test_the_defined_term_and_summary_are_in_each_blocks_system_prompt() -> None:
    chat = _DocumentChat()
    pipeline = _pipeline(chat)
    seen: list[str] = []
    original = pipeline.translate

    def spy(request: TranslationRequest, source: object = None) -> object:
        seen.append(request.document_summary or "")
        assert request.defined_terms is not None
        assert [t.source_term for t in request.defined_terms] == ["Insured"]
        return original(request, source)  # type: ignore[arg-type]

    pipeline.translate = spy  # type: ignore[method-assign,assignment]
    translate_document(pipeline, _document(), _request("summary", "defined_terms"))
    assert seen == ["Purpose: a policy.\nParties: the Insured.\nRegister: formal."] * len(BLOCKS)


def test_window_shows_neighbours_and_the_models_own_previous_output() -> None:
    chat = _DocumentChat()
    translate_document(
        _pipeline(chat), _document(), _request("window"), concurrency=4, window_size=1
    )
    first, second, *_, last = chat.translations
    assert "Before:" not in first
    assert f"After:\n<<<\n{BLOCKS[1]}\n>>>" in first
    assert f"Before:\n<<<\n{BLOCKS[0]}\n>>>" in second
    # The previous target is the model's own translation of block 0, never a reference.
    assert f"Your translation of the text before:\n<<<\nTH({BLOCKS[0]})\n>>>" in second
    assert "After:" not in last


def test_window_translates_in_order_whatever_the_concurrency() -> None:
    chat = _DocumentChat()
    translate_document(_pipeline(chat), _document(), _request("window"), concurrency=8)
    order = [next(b for b in BLOCKS if f"[1] {b}" in user) for user in chat.translations]
    assert order == BLOCKS


def test_with_only_a_skipped_block_gives_its_existing_translation() -> None:
    chat = _DocumentChat()
    translate_document(
        _pipeline(chat),
        _document(),
        _request("window"),
        only={1},
        existing={0: "มาตรา ๑ ฉบับเดิม"},
        window_size=1,
    )
    [user] = chat.translations
    assert "Your translation of the text before:\n<<<\nมาตรา ๑ ฉบับเดิม\n>>>" in user


def test_a_failed_previous_block_leaves_no_previous_target() -> None:
    class _FailingSecond(_DocumentChat):
        def complete(self, system: str, user: str) -> ChatCompletion:
            if f"[1] {BLOCKS[0]}" in user:
                raise TimeoutError("provider timed out")
            return super().complete(system, user)

    chat = _FailingSecond()
    result = translate_document(_pipeline(chat), _document(), _request("window"), window_size=1)
    assert result.blocks[0].status == "failed"
    second = chat.translations[0]
    assert f"Before:\n<<<\n{BLOCKS[0]}" in second
    assert "Your translation of the text before" not in second


def test_stop_is_asked_before_the_summary_call() -> None:
    chat = _DocumentChat()
    with pytest.raises(DocumentCancelledError):
        translate_document(_pipeline(chat), _document(), _request("summary"), stop=lambda: True)
    assert chat.summaries == 0


def test_a_rate_limited_summary_warns_and_the_blocks_still_translate() -> None:
    chat = _DocumentChat(fail_summary=_RateLimitError())
    result = translate_document(_pipeline(chat), _document(), _request("summary"))
    assert result.report.translated == len(BLOCKS)
    assert result.report.document_warnings == [
        DOCUMENT_CONTEXT_FAILED_WARNING.format(error="_RateLimitError")
    ]


def test_a_failed_summary_warns_and_no_summary_section_is_sent() -> None:
    chat = _DocumentChat(fail_summary=ValueError("boom"))
    result = translate_document(_pipeline(chat), _document(), _request("summary"))
    assert result.report.document_warnings == [
        "document summary failed (ValueError); translated without one"
    ]
    assert result.report.translated == len(BLOCKS)


def test_without_document_features_nothing_changes() -> None:
    chat = _DocumentChat()
    result = translate_document(_pipeline(chat), _document(), _request(), concurrency=4)
    assert chat.summaries == chat.proposals == 0
    assert result.report.prompt_version is not None
    assert result.report.prompt_version.startswith("translate.v1@")
    assert result.report.usage.input_tokens == len(BLOCKS) * 10


def test_ui_adds_the_chosen_features_to_the_mode() -> None:
    request = TranslationRequest(text="", source_lang="en", target_lang="th", mode=Mode.FULL)
    added = _with_document_context(request, ["window", "summary"])
    assert not isinstance(added, str)
    assert added.features == [*FULL, "summary", "window"]
    assert _with_document_context(request, []) is request
    assert _with_document_context(request, ["telepathy"]) == "Unknown document context option."
    google = request.model_copy(update={"mode": Mode.GOOGLE})
    assert isinstance(_with_document_context(google, ["summary"]), str)


@pytest.fixture
def patched(monkeypatch: pytest.MonkeyPatch) -> Callable[[_DocumentChat], None]:
    def install(chat: _DocumentChat) -> None:
        monkeypatch.setattr(documents_cli, "get_settings", lambda: Settings(_env_file=None))
        monkeypatch.setattr(documents_cli, "build_or_exit", lambda *a, **k: _pipeline(chat))

    return install


def test_cli_takes_the_features_and_window_size(
    patched: Callable[[_DocumentChat], None], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    chat = _DocumentChat()
    patched(chat)
    out = tmp_path / "out.docx"
    result = CliRunner().invoke(
        cli.app,
        [
            "translate-document",
            str(FIXTURES / "policy_en.docx"),
            "--out",
            str(out),
            "--features",
            ",".join([*FULL, "summary", "window"]),
            "--window-size",
            "1",
        ],
    )
    assert result.exit_code == 0, result.output
    assert out.exists()
    assert chat.summaries == 1
    assert any("Before:" in user for user in chat.translations)


def test_api_takes_a_feature_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    chat = _DocumentChat()
    app.dependency_overrides[get_pipeline] = lambda: _pipeline(chat)
    app.dependency_overrides[get_document_options] = lambda: DocumentOptions(
        limits=DocumentLimits(max_bytes=5 * 1024 * 1024, max_pages=50, max_blocks=500),
        concurrency=2,
        window_size=1,
    )
    try:
        client = TestClient(app)
        data = (FIXTURES / "policy_en.docx").read_bytes()
        response = client.post(
            "/translate/document",
            files={"file": ("policy.docx", data)},
            data={
                "source_lang": "en",
                "target_lang": "th",
                "features": ",".join([*FULL, "summary", "defined_terms"]),
            },
        )
        assert response.status_code == 200, response.text
        assert chat.summaries == 1
        bad = client.post(
            "/translate/document",
            files={"file": ("policy.docx", data)},
            data={"source_lang": "en", "target_lang": "th", "features": "telepathy"},
        )
        assert bad.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_document_mode_is_full_plus_summary_and_window() -> None:
    # ADR 0013: what PAR-177 measured to help on ordered documents; `full` is unchanged.
    document = FEATURES[Mode.DOCUMENT]
    assert document.enabled == [*FULL, "summary", "window"]
    assert not FEATURES[Mode.FULL].document_template
    assert not any(m.value.startswith("document-minus") for m in Mode)


def test_document_mode_summarises_once_and_shows_neighbours() -> None:
    chat = _DocumentChat()
    request = TranslationRequest(text="", source_lang="en", target_lang="th", mode=Mode.DOCUMENT)
    result = translate_document(_pipeline(chat), _document(), request, concurrency=4)
    assert chat.summaries == 1
    assert chat.proposals == 0  # defined_terms stays opt-in
    assert "Before:" in chat.translations[1]
    assert result.report.mode == "document"
    assert result.report.prompt_version is not None
    assert result.report.prompt_version.startswith("translate.v2@")
