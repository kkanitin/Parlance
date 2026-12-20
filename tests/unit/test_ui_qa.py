"""Terminology QA page (PAR-101): one pair or a batch file, highlights and the CSV report."""

import csv
import io
import json
import logging
import re
from collections.abc import Iterator
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from parlance.api.app import MAX_QA_PAIRS, app, get_glossary
from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair
from parlance.profiles import get_profile
from parlance.sources import segmentation
from parlance.sources.plain_text import PlainTextSource
from parlance.terminology_qa import TerminologyChecker
from parlance.terminology_qa.batch_file import read_pairs_file
from parlance.terminology_qa.check import TerminologyQaRequest
from parlance.ui.highlight import MarkedText, finding_mark, mark_pair
from parlance.ui.qa import report_filename

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "docs" / "results" / "2026-11-09-terminology-qa-v0.2-references"

# insured: approved term used; policy: approved term missing, banned variant นโยบาย used.
SOURCE = "The insured must read the policy."
TARGET = "ผู้เอาประกันภัยต้องอ่านนโยบาย"
GOOD_TARGET = "ผู้เอาประกันภัยต้องอ่านกรมธรรม์"
MARK = re.compile(r'<mark class="term term-(\w+)" title="[^"]*">([^<]*)</mark>')


@pytest.fixture
def glossary(glossary_terms: list[GlossaryTerm]) -> InMemoryGlossaryRepository:
    return InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms))


@pytest.fixture
def client(glossary: InMemoryGlossaryRepository) -> Iterator[TestClient]:
    app.dependency_overrides[get_glossary] = lambda: glossary
    yield TestClient(app)
    app.dependency_overrides.clear()


def _check(client: TestClient, source: str = SOURCE, target: str = TARGET) -> str:
    response = client.post(
        "/ui/qa/check",
        data={"source_text": source, "target_text": target, "pair": "en-th", "domain": "insurance"},
    )
    assert response.status_code == 200
    return response.text


def _batch(client: TestClient, body: str, name: str = "pairs.csv", **data: str) -> str:
    response = client.post(
        "/ui/qa/batch",
        data={"pair": "en-th", "domain": "insurance", **data},
        files={"pairs_file": (name, body.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200, response.text
    return response.text


def _download(client: TestClient, batch_html: str) -> tuple[str, list[dict[str, str]]]:
    fields = re.findall(r'name="rows" value="([^"]*)"', batch_html)
    name = unescape(re.findall(r'name="name" value="([^"]*)"', batch_html)[0])
    response = client.post(
        "/ui/qa/report",
        files=[("rows", (None, unescape(f))) for f in fields] + [("name", (None, name))],
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.content.startswith(b"\xef\xbb\xbf")  # BOM: Excel reads Thai as UTF-8
    return response.headers["content-disposition"], list(
        csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))
    )


# --- page ---------------------------------------------------------------------


def test_page_has_both_forms_and_a_nav_link(client: TestClient) -> None:
    html = client.get("/ui/qa").text
    assert 'hx-post="/ui/qa/check"' in html
    assert 'hx-post="/ui/qa/batch"' in html
    assert '<a href="/ui/qa" aria-current="page">Terminology QA</a>' in html
    assert f"Up to {MAX_QA_PAIRS} pairs" in html
    assert 'href="/ui/qa"' in client.get("/ui").text


def test_ui_routes_stay_out_of_the_openapi_schema(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert not [path for path in paths if path.startswith("/ui")]


# --- one pair -----------------------------------------------------------------


def test_one_pair_marks_found_missing_and_wrong_terms(client: TestClient) -> None:
    html = _check(client)
    source, target = html.split("<h3>Target</h3>", 1)
    assert MARK.findall(source) == [("found", "insured"), ("wrong", "policy")]
    assert MARK.findall(target) == [("found", "ผู้เอาประกันภัย"), ("wrong", "นโยบาย")]
    # A wrong term is listed with the term to use, and only once: not also as missing.
    assert 'wrong term: <span lang="th">นโยบาย</span>, use' in target
    assert "missing:" not in target
    assert '✗ wrong term used: <span lang="th">นโยบาย</span>' in html
    assert "term accuracy 50%" in html


def test_a_pair_with_every_term_right_has_no_missing_list(client: TestClient) -> None:
    html = _check(client, target=GOOD_TARGET)
    assert {mark for mark, _ in MARK.findall(html)} == {"found"}
    assert "missing:" not in html
    assert "term accuracy 100%" in html


def test_a_term_missing_with_no_variant_is_red_in_the_source_only(client: TestClient) -> None:
    html = _check(client, target="ผู้เอาประกันภัยต้องอ่านเอกสาร")
    source, target = html.split("<h3>Target</h3>", 1)
    assert ("missing", "policy") in MARK.findall(source)
    assert MARK.findall(target) == [("found", "ผู้เอาประกันภัย")]
    assert 'missing: <span lang="th">กรมธรรม์</span>' in target


def test_thai_to_english_is_marked_too(client: TestClient) -> None:
    response = client.post(
        "/ui/qa/check",
        data={
            "source_text": TARGET,
            "target_text": "The insured must read the policy.",
            "pair": "th-en",
            "domain": "insurance",
        },
    )
    source, target = response.text.split("<h3>Target</h3>", 1)
    assert ("found", "ผู้เอาประกันภัย") in MARK.findall(source)
    assert ("found", "insured") in MARK.findall(target)
    assert '<div class="segment-text qa-text" lang="th">' in source
    assert '<div class="segment-text qa-text" lang="en">' in target


def test_text_is_escaped(client: TestClient) -> None:
    html = _check(client, source="The insured <b>must</b> read.", target="<script>x</script>")
    assert "<script>x</script>" not in html
    assert "&lt;b&gt;must&lt;/b&gt;" in html


def test_a_source_without_terms_says_so(client: TestClient) -> None:
    assert "No glossary terms found in the source." in _check(client, source="Hello there.")


@pytest.mark.parametrize("field", ["source_text", "target_text"])
def test_empty_text_is_422(client: TestClient, field: str) -> None:
    data = {"source_text": SOURCE, "target_text": TARGET, "pair": "en-th", field: "  "}
    response = client.post("/ui/qa/check", data=data)
    assert response.status_code == 422
    assert "Enter both the source text and the target text." in response.text


def test_unknown_language_is_422(client: TestClient) -> None:
    response = client.post(
        "/ui/qa/check", data={"source_text": SOURCE, "target_text": TARGET, "pair": "xx-th"}
    )
    assert response.status_code == 422
    assert 'class="panel error"' in response.text


class DownGlossary:
    def terms_for(self, pair: LangPair, domain: str) -> list[GlossaryTerm]:
        raise OperationalError("SELECT ... (%(x)s)", {"x": SOURCE}, Exception(TARGET))

    def upsert(self, terms: object) -> int:
        return 0


def test_glossary_outage_is_503_and_logs_no_text(caplog: pytest.LogCaptureFixture) -> None:
    app.dependency_overrides[get_glossary] = DownGlossary
    try:
        with caplog.at_level(logging.DEBUG):
            client = TestClient(app)
            single = client.post(
                "/ui/qa/check", data={"source_text": SOURCE, "target_text": TARGET}
            )
            batch = client.post(
                "/ui/qa/batch",
                files={"pairs_file": ("p.csv", f"source,target\n{SOURCE},{TARGET}\n".encode())},
            )
    finally:
        app.dependency_overrides.clear()
    for response in (single, batch):
        assert response.status_code == 503
        assert "The glossary is not available" in response.text
    assert "Glossary read failed: OperationalError" in caplog.text
    assert SOURCE not in caplog.text
    assert TARGET not in caplog.text


# --- batch --------------------------------------------------------------------


BATCH = (
    "id,source,target\n"
    f"bad,{SOURCE},{TARGET}\n"
    f"good,{SOURCE},{GOOD_TARGET}\n"
    "none,Hello there.,สวัสดี\n"
)


def test_batch_shows_the_summary_and_only_pairs_with_problems(client: TestClient) -> None:
    html = _batch(client, BATCH)
    assert "<b>3</b>Pairs checked (2 contain glossary terms)" in html
    # Same three statuses as the pair list and the CSV; accuracy is the CLI's figure.
    assert "<b>4</b>Glossary terms found: 3 found, 0 missing, 1 wrong term" in html
    assert "<b>75.0%</b>Term accuracy (3 of 4 terms used the approved term)" in html
    assert "<b>1</b>Pairs with a wrong term" in html
    assert "Pairs to fix (1)" in html
    assert html.count('<details class="qa-pair">') == 1
    summary = html.split('<details class="qa-pair">', 1)[1].split("</summary>", 1)[0]
    assert "<strong>bad</strong>" in summary
    assert '<span class="chip">en-GB-&gt;th-TH</span>' in summary
    assert '<span class="pill wrong">1 wrong term</span>' in summary
    assert "missing" not in summary
    assert "<strong>good</strong>" not in html
    assert ("wrong", "นโยบาย") in MARK.findall(html)


def test_batch_with_nothing_wrong_says_so(client: TestClient) -> None:
    html = _batch(client, f"source,target\n{SOURCE},{GOOD_TARGET}\n")
    assert "Pairs to fix (0)" in html
    assert "Every glossary term found was translated with its approved term." in html


def test_batch_reads_jsonl_and_its_direction_column(client: TestClient) -> None:
    rows = [
        {"id": "a", "source": SOURCE, "target": TARGET, "direction": "en->th"},
        {
            "id": "b",
            "source": TARGET,
            "target": "The insured must read the guide.",
            "direction": "th->en",
        },
    ]
    body = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    html = _batch(client, body, name="pairs.jsonl", pair="th-en")
    assert "<td>en-GB-&gt;th-TH</td>" in html
    assert "<td>th-TH-&gt;en-GB</td>" in html


def test_report_has_one_row_per_term_found(client: TestClient) -> None:
    disposition, rows = _download(client, _batch(client, BATCH, name="claims batch.csv"))
    assert disposition == 'attachment; filename="claims-batch-terminology-qa.csv"'
    assert list(rows[0]) == [
        "pair_id",
        "direction",
        "source_term",
        "approved_term",
        "status",
        "wrong_variant",
    ]
    assert [(r["pair_id"], r["source_term"], r["status"], r["wrong_variant"]) for r in rows] == [
        ("bad", "insured", "found", ""),
        ("bad", "policy", "wrong term", "นโยบาย"),
        ("good", "insured", "found", ""),
        ("good", "policy", "found", ""),
    ]
    assert {r["direction"] for r in rows} == {"en-GB->th-TH"}
    assert rows[1]["approved_term"] == "กรมธรรม์"


def test_report_of_a_batch_without_terms_is_just_the_header(client: TestClient) -> None:
    _, rows = _download(client, _batch(client, "source,target\nHello there.,สวัสดี\n"))
    assert rows == []


def test_report_rejects_rows_it_cannot_read(client: TestClient) -> None:
    response = client.post("/ui/qa/report", files=[("rows", (None, '[{"pair_id": 1}]'))])
    assert response.status_code == 422
    assert "The report could not be read" in response.text


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("pairs.csv", "pairs-terminology-qa.csv"),
        ("ชุดทดสอบ.jsonl", "pairs-terminology-qa.csv"),
        ('a"b;c.csv', "a-b-c-terminology-qa.csv"),
    ],
)
def test_report_filename_is_safe_in_a_header(name: str, expected: str) -> None:
    assert report_filename(name) == expected


@pytest.mark.parametrize(
    ("name", "body", "message"),
    [
        ("pairs.txt", "source,target\na,b\n", "unsupported file type '.txt'"),
        ("pairs.csv", "wrong_column\nx\n", "needs a source (or source_text) column"),
        ("pairs.csv", "source,target\n,b\n", "pairs.csv:2: empty source"),
        ("pairs.jsonl", "{not json\n", "pairs.jsonl:1: invalid JSON"),
        ("pairs.csv", "source,target\n", "pairs.csv: no pairs"),
    ],
)
def test_a_file_that_cannot_be_read_is_422(
    client: TestClient, name: str, body: str, message: str
) -> None:
    response = client.post(
        "/ui/qa/batch", files={"pairs_file": (name, body.encode("utf-8"), "text/csv")}
    )
    assert response.status_code == 422
    assert message in unescape(response.text)


def test_a_file_that_is_not_utf8_is_422(client: TestClient) -> None:
    body = f"source,target\n{SOURCE},{TARGET}\n".encode("cp874")
    response = client.post("/ui/qa/batch", files={"pairs_file": ("pairs.csv", body, "text/csv")})
    assert response.status_code == 422
    assert "is not UTF-8 text" in response.text


def test_too_large_batch_is_422(client: TestClient) -> None:
    body = "source,target\n" + f"{SOURCE},{TARGET}\n" * (MAX_QA_PAIRS + 1)
    response = client.post(
        "/ui/qa/batch", files={"pairs_file": ("pairs.csv", body.encode("utf-8"), "text/csv")}
    )
    assert response.status_code == 422
    assert f"check at most {MAX_QA_PAIRS} at a time" in response.text


# --- highlights ---------------------------------------------------------------


def _marks(text: MarkedText) -> list[tuple[str | None, str]]:
    return [(piece.mark, piece.text) for piece in text.pieces if piece.mark]


def test_a_banned_variant_inside_the_approved_term_is_not_wrong() -> None:
    # The post-check masks approved terms first; the marks must agree with it.
    term = GlossaryTerm(
        term_id="t-1",
        source_lang="en",
        target_lang="th",
        target_locale="th-TH",
        domain="insurance",
        source_term="insurer",
        target_term="ผู้รับประกันภัย",
        forbidden_variants=["ผู้รับประกัน"],
    )
    checker = TerminologyChecker(InMemoryGlossaryRepository([term]))
    request = TerminologyQaRequest(
        source_text="The insurer pays.",
        target_text="ผู้รับประกันภัยจ่าย",
        source_lang="en",
        target_lang="th",
    )
    report = checker.check(request)
    marked = mark_pair(
        report, request.source_text, request.target_text, get_profile("en"), get_profile("th")
    )
    assert _marks(marked.target) == [("found", "ผู้รับประกันภัย")]


def test_text_whose_offsets_cannot_line_up_is_shown_unmarked(client: TestClient) -> None:
    decomposed_sara_am = "ํา"  # normalizes to one character: offsets would drift
    html = _check(client, target=f"ผู้เอาประกันภัยต้องอ่านนโยบาย{decomposed_sara_am}")
    _, target = html.split("<h3>Target</h3>", 1)
    assert MARK.findall(target.split("<table>", 1)[0]) == []
    assert "Terms could not be marked in this text" in target
    assert "✗ wrong term used" in target  # the table still has the result


def test_whitespace_is_collapsed_and_marks_still_line_up(client: TestClient) -> None:
    html = _check(client, source="The   insured\n\nmust read the\tpolicy.")
    source = html.split("<h3>Target</h3>", 1)[0]
    assert "The <mark" in source
    assert MARK.findall(source) == [("found", "insured"), ("wrong", "policy")]


def test_highlights_match_the_qa_result_for_every_par41_demo_pair() -> None:
    """Acceptance (PAR-101): on the committed PAR-41 demo, the marks agree with the report.

    - every approved term the report counts as hit is marked found in the target;
    - nothing is marked found in the target for a term the report counts as missed;
    - the missing and wrong lists are the report's missed and forbidden terms, each once;
    - each term's first occurrence in the source is marked where the matcher found it
      (fuzzy and partial-word matches too), with the term's status;
    - every source mark is one of the report's terms, with that term's status.
    """
    committed = json.loads((DEMO / "summary.json").read_text(encoding="utf-8"))
    terms = read_glossary_csv(ROOT / committed["glossary"])
    checker = TerminologyChecker(InMemoryGlossaryRepository(terms + reverse_terms(terms)))
    pairs = read_pairs_file(
        ROOT / committed["pairs_file"], source_lang="en", target_lang="th", domain="insurance"
    )
    checked = 0
    for pair in pairs:
        report = checker.check(pair)
        source_profile, target_profile = (
            get_profile(pair.source_lang),
            get_profile(pair.target_lang),
        )
        marked = mark_pair(
            report, pair.source_text, pair.target_text, source_profile, target_profile
        )
        assert marked.source.marked, pair.id
        assert marked.target.marked, pair.id

        target_marks = _marks(marked.target)
        found_texts = {
            target_profile.normalize(text) for mark, text in target_marks if mark == "found"
        }
        for finding in report.terms:
            approved = target_profile.normalize(finding.target_term)
            pattern = target_profile.term_pattern(approved)
            matched = any(pattern.search(text) for text in found_texts)
            assert matched == (finding.status == "hit"), (pair.id, finding.term_id)
        # Each finding is listed once by status: missing (no banned variant) or wrong.
        assert [f.term_id for f in marked.missing] == [
            f.term_id for f in report.terms if f.status == "missed" and not f.forbidden_variant
        ], pair.id
        assert [f.term_id for f in marked.wrong] == report.report.forbidden_used, pair.id

        # What the matcher matched for each finding: its segment's normalized text[start:end].
        segments = segmentation.segment(PlainTextSource(pair.source_text).load(), source_profile)
        matched_text = {
            f.term_id: source_profile.normalize(segments[f.segment].text)[f.start : f.end]
            for f in report.terms
        }
        source_marks = [(m, source_profile.normalize(t)) for m, t in _marks(marked.source)]
        for finding in report.terms:  # first occurrence marked, with its status
            expected = (finding_mark(finding), matched_text[finding.term_id])
            assert expected in source_marks, (pair.id, finding.term_id)
        for mark, text in source_marks:  # and every mark is one of the report's terms
            owners = [
                f
                for f in report.terms
                if text == matched_text[f.term_id]
                or source_profile.term_pattern(source_profile.normalize(f.source_term)).fullmatch(
                    text
                )
            ]
            assert mark in {finding_mark(f) for f in owners}, (pair.id, text)
        checked += len(report.terms)
    assert checked == committed["terms_found"]


def test_a_partial_word_match_is_flagged_loose_even_at_a_perfect_score(
    glossary: InMemoryGlossaryRepository,
) -> None:
    # PAR-41: "license" was matched inside "licensed" with fuzzy_score 100.
    request = TerminologyQaRequest(
        source_text="A company that is licensed to undertake the business.",
        target_text="บริษัทที่ได้รับอนุญาต",
        source_lang="en",
        target_lang="th",
    )
    terms = read_glossary_csv(ROOT / "data" / "public" / "v0.2" / "glossary.csv")
    report = TerminologyChecker(InMemoryGlossaryRepository(terms)).check(request)
    license_term = next(f for f in report.terms if f.source_term == "license")
    assert license_term.fuzzy_score == 100.0
    marked = mark_pair(
        report, request.source_text, request.target_text, get_profile("en"), get_profile("th")
    )
    assert license_term.term_id in marked.loose
    assert ("missing", "license") in _marks(marked.source)  # marked where the matcher saw it


def test_an_exact_match_is_not_flagged_loose(client: TestClient) -> None:
    html = _check(client)
    assert "(loose match)" not in html


def test_a_pair_checked_with_no_domain_says_there_is_nothing_to_check(client: TestClient) -> None:
    response = client.post(
        "/ui/qa/check",
        data={"source_text": SOURCE, "target_text": TARGET, "pair": "en-th", "domain": ""},
    )
    assert response.status_code == 200
    assert "No domain given: there is no glossary to check against." in response.text
