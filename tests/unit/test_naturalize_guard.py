"""Naturalize guard (PAR-220): a rewrite is kept only if L1 gates and L2 terms still pass."""

import pytest

from parlance.models import GlossaryTerm
from parlance.naturalize import guard
from parlance.naturalize.guard import (
    FORBIDDEN_USED,
    LENGTH_CHANGED,
    NEGATION_CHANGED,
    TERMS_LOST,
    GuardVerdict,
    check_rewrite,
)
from parlance.profiles import LanguageProfile, get_profile
from parlance.scoring.gates import GateInput, GateRun
from parlance.scoring.models import GATE_NAMES, GateEvidence, GateResult

EN = get_profile("en")
TH = get_profile("th")


def _term(
    term_id: str,
    source_term: str,
    target_term: str,
    *,
    source_lang: str = "en",
    target_lang: str = "th",
    forbidden: tuple[str, ...] = (),
) -> GlossaryTerm:
    return GlossaryTerm(
        term_id=term_id,
        source_lang=source_lang,
        target_lang=target_lang,
        domain="insurance",
        source_term=source_term,
        target_term=target_term,
        forbidden_variants=list(forbidden),
    )


INSURER = _term("insurer", "insurer", "ผู้รับประกันภัย", forbidden=("บริษัทประกัน",))
COMPENSATION = _term("compensation", "compensation", "ค่าสินไหมทดแทน")
EN_TH_GLOSSARY = [INSURER, COMPENSATION]

INSURER_TH_EN = _term("insurer~rev", "ผู้รับประกันภัย", "insurer", source_lang="th", target_lang="en")
COMPENSATION_TH_EN = _term(
    "compensation~rev", "ค่าสินไหมทดแทน", "compensation", source_lang="th", target_lang="en"
)
TH_EN_GLOSSARY = [INSURER_TH_EN, COMPENSATION_TH_EN]


def _check(
    source: str,
    draft: str,
    rewrite: str,
    *,
    source_profile: LanguageProfile = EN,
    target_profile: LanguageProfile = TH,
    terms: list[GlossaryTerm] | None = None,
    glossary: list[GlossaryTerm] | None = None,
    document_terms: list[GlossaryTerm] | None = None,
) -> GuardVerdict:
    expected = [] if terms is None else terms
    return check_rewrite(
        source,
        draft,
        rewrite,
        source_profile=source_profile,
        target_profile=target_profile,
        expected_terms=expected,
        glossary=expected if glossary is None else glossary,
        document_terms=document_terms,
    )


PAY = "The insurer will pay compensation."
PAY_DRAFT = "ผู้รับประกันภัยจะจ่ายค่าสินไหมทดแทน"


def test_identical_rewrite_is_accepted() -> None:
    verdict = _check(PAY, PAY_DRAFT, PAY_DRAFT, terms=EN_TH_GLOSSARY)
    assert verdict == GuardVerdict(accepted=True, reasons=())


def test_changed_amount_is_rejected_for_facts() -> None:
    verdict = _check(
        "The premium is 5,000 baht per year.",
        "เบี้ยประกันภัยคือ 5,000 บาทต่อปี",
        "เบี้ยประกันภัยปีละ 6,000 บาท",
    )
    assert verdict == GuardVerdict(accepted=False, reasons=("facts",))


def test_dropped_negation_is_rejected_for_negation() -> None:
    verdict = _check(
        "กรมธรรม์ไม่คุ้มครองความเสียหายจากน้ำท่วม",
        "The policy does not cover flood damage.",
        "The policy covers flood damage.",
        source_profile=TH,
        target_profile=EN,
    )
    assert verdict == GuardVerdict(accepted=False, reasons=("negation",))


def test_changed_clause_reference_is_rejected_for_identifiers() -> None:
    verdict = _check(
        "Subject to Section 5, the insurer shall pay.",
        "ภายใต้มาตรา 5 ผู้รับประกันภัยต้องจ่าย",
        "ภายใต้มาตรา 6 ผู้รับประกันภัยต้องจ่าย",
    )
    assert not verdict.accepted
    # The section number is a number too, so the facts gate catches it as well.
    assert "identifiers" in verdict.reasons


def test_lost_glossary_term_is_rejected_for_terms() -> None:
    # "ผู้รับประกัน" is a plausible shortening, not a forbidden variant, but not the
    # approved term either.
    verdict = _check(PAY, PAY_DRAFT, "ผู้รับประกันจะจ่ายค่าสินไหมทดแทน", terms=EN_TH_GLOSSARY)
    assert verdict == GuardVerdict(accepted=False, reasons=(TERMS_LOST,))


def test_new_forbidden_variant_is_rejected_for_forbidden() -> None:
    # The approved term stays, so only the forbidden variant is new.
    verdict = _check(
        PAY,
        PAY_DRAFT,
        "บริษัทประกันหรือผู้รับประกันภัยจะจ่ายค่าสินไหมทดแทน",
        terms=EN_TH_GLOSSARY,
    )
    assert verdict == GuardVerdict(accepted=False, reasons=(FORBIDDEN_USED,))


def test_a_term_the_draft_missed_too_does_not_reject() -> None:
    draft = "ผู้รับประกันจะจ่ายค่าสินไหมทดแทน"
    verdict = _check(PAY, draft, "ผู้รับประกันจะจ่ายค่าสินไหมทดแทนให้", terms=EN_TH_GLOSSARY)
    assert verdict.accepted


def test_a_forbidden_variant_the_draft_used_too_does_not_reject() -> None:
    draft = "บริษัทประกันจะจ่ายค่าสินไหมทดแทน"
    verdict = _check(PAY, draft, "บริษัทประกันจะจ่ายค่าสินไหมทดแทนให้", terms=EN_TH_GLOSSARY)
    assert verdict.accepted


def test_a_gate_the_draft_already_fails_the_same_way_does_not_reject() -> None:
    source = "The premium is 5,000 baht per year."
    draft = "เบี้ยประกันภัยคือ 6,000 บาทต่อปี"
    verdict = _check(source, draft, "เบี้ยประกันภัยปีละ 6,000 บาท")
    assert verdict.accepted


def test_a_gate_the_draft_fails_is_still_checked_for_new_evidence() -> None:
    source = "The premium is 5,000 baht per year, payable within 30 days."
    draft = "เบี้ยประกันภัยคือ 6,000 บาทต่อปี ชำระภายใน 30 วัน"
    rewrite = "เบี้ยประกันภัยปีละ 6,000 บาท ชำระภายใน 45 วัน"
    assert _check(source, draft, rewrite) == GuardVerdict(accepted=False, reasons=("facts",))


def test_natural_reordering_en_th_is_accepted() -> None:
    verdict = _check(
        "Within 15 days of receiving all documents, the insurer will pay compensation.",
        "ภายใน 15 วันนับแต่ได้รับเอกสารครบถ้วน ผู้รับประกันภัยจะจ่ายค่าสินไหมทดแทน",
        "ผู้รับประกันภัยจะจ่ายค่าสินไหมทดแทนภายใน 15 วันนับแต่ได้รับเอกสารครบถ้วน",
        terms=EN_TH_GLOSSARY,
    )
    assert verdict == GuardVerdict(accepted=True, reasons=())


def test_natural_reordering_th_en_keeps_negations_and_terms() -> None:
    verdict = _check(
        "ผู้รับประกันภัยจะไม่จ่ายค่าสินไหมทดแทน หากผู้เอาประกันภัยไม่แจ้งภายใน 30 วัน",
        "The insurer will not pay compensation if the insured does not give notice within 30 days.",
        "If the insured does not give notice within 30 days, the insurer will not pay "
        "compensation.",
        source_profile=TH,
        target_profile=EN,
        terms=TH_EN_GLOSSARY,
    )
    assert verdict == GuardVerdict(accepted=True, reasons=())


def test_several_reasons_come_back_sorted() -> None:
    verdict = _check(
        "The insurer will pay compensation of 5,000 baht.",
        "ผู้รับประกันภัยจะจ่ายค่าสินไหมทดแทน 5,000 บาท",
        "บริษัทประกันจะจ่ายค่าสินไหมทดแทน 6,000 บาท",
        terms=EN_TH_GLOSSARY,
    )
    assert verdict == GuardVerdict(accepted=False, reasons=("facts", FORBIDDEN_USED, TERMS_LOST))
    assert list(verdict.reasons) == sorted(set(verdict.reasons))


@pytest.mark.parametrize(
    ("source", "draft", "rewrite", "source_profile", "target_profile"),
    [
        (
            "The insured must notify the insurer within 30 days.",
            "ผู้เอาประกันภัยจะต้องทำการแจ้งให้ผู้รับประกันภัยทราบภายในระยะเวลา 30 วัน",
            "ผู้เอาประกันภัยต้องแจ้งผู้รับประกันภัยภายใน 30 วัน",
            EN,
            TH,
        ),
        (
            "ผู้เอาประกันภัยต้องแจ้งภายใน 30 วัน",
            "The insured is required to give notice within a period of 30 days.",
            "The insured must give notice within 30 days.",
            TH,
            EN,
        ),
    ],
    ids=["en-th", "th-en"],
)
def test_a_shorter_one_sentence_rewrite_does_not_trip_omission(
    source: str,
    draft: str,
    rewrite: str,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
) -> None:
    verdict = _check(
        source, draft, rewrite, source_profile=source_profile, target_profile=target_profile
    )
    assert verdict == GuardVerdict(accepted=True, reasons=())


def _fake_runs(
    monkeypatch: pytest.MonkeyPatch, draft: list[GateResult], rewrite: list[GateResult]
) -> None:
    """Make `run_gates` return ``draft`` for the draft's input and ``rewrite`` otherwise."""

    def run_gates(data: GateInput) -> GateRun:
        results = draft if data.target_text == "draft" else rewrite
        return GateRun(document=results, units=[])

    monkeypatch.setattr(guard, "run_gates", run_gates)


def _passing(*, but: GateResult | None = None) -> list[GateResult]:
    return [
        but if but is not None and but.gate == name else GateResult(gate=name, passed=True)
        for name in GATE_NAMES
    ]


def test_evidence_is_compared_without_its_segment_index(monkeypatch: pytest.MonkeyPatch) -> None:
    def failed(segment_index: int) -> GateResult:
        evidence = GateEvidence(kind="negation", segment_index=segment_index, text="not")
        return GateResult(gate="negation", passed=False, evidence=[evidence])

    _fake_runs(monkeypatch, _passing(but=failed(0)), _passing(but=failed(1)))
    assert _check("source", "draft", "rewrite").accepted


def test_a_gate_not_run_never_rejects(monkeypatch: pytest.MonkeyPatch) -> None:
    evidence = [GateEvidence(kind="placeholder", text="{name}")]
    not_run = GateResult(gate="format", passed=None, reason="not run", evidence=evidence)
    _fake_runs(monkeypatch, _passing(), _passing(but=not_run))
    assert _check("source", "draft", "rewrite").accepted


# --- Draft against rewrite (PAR-220 review) ----------------------------------------------


@pytest.mark.parametrize(
    ("source", "draft", "rewrite", "source_profile", "target_profile"),
    [
        (
            "The policy covers flood damage.",
            "กรมธรรม์คุ้มครองความเสียหายจากน้ำท่วม",
            "กรมธรรม์ไม่คุ้มครองความเสียหายจากน้ำท่วม",
            EN,
            TH,
        ),
        (
            "กรมธรรม์คุ้มครองความเสียหายจากน้ำท่วม",
            "The policy covers flood damage.",
            "The policy does not cover flood damage.",
            TH,
            EN,
        ),
        (
            "ผู้เอาประกันภัยต้องแจ้งผู้รับประกันภัย",
            "The insured must notify the insurer.",
            "The insured need not notify the insurer.",
            TH,
            EN,
        ),
    ],
    ids=["en-th", "th-en", "need-not"],
)
def test_an_added_negation_is_rejected(
    source: str,
    draft: str,
    rewrite: str,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
) -> None:
    verdict = _check(
        source, draft, rewrite, source_profile=source_profile, target_profile=target_profile
    )
    assert not verdict.accepted
    assert NEGATION_CHANGED in verdict.reasons


@pytest.mark.parametrize(
    "rewrite",
    ["อ่าน", "...", "-", "\u200b", "อ่าน\u200b"],
)
def test_a_fragment_of_the_draft_is_rejected_for_length(rewrite: str) -> None:
    verdict = _check("Read your policy.", "อ่านกรมธรรม์ของท่าน", rewrite)
    assert LENGTH_CHANGED in verdict.reasons


def test_most_of_a_longer_draft_dropped_is_rejected_for_length() -> None:
    verdict = _check(
        "Please keep this document in a safe place for future reference.",
        "โปรดเก็บเอกสารฉบับนี้ไว้ในที่ปลอดภัยเพื่อใช้อ้างอิงในอนาคต",
        "โปรดเก็บเอกสาร",
    )
    assert not verdict.accepted
    assert LENGTH_CHANGED in verdict.reasons


@pytest.mark.parametrize(
    ("source", "draft", "rewrite"),
    [
        (  # the next sentence merged in
            "Read your policy carefully.",
            "อ่านกรมธรรม์ของท่านอย่างละเอียด",
            "อ่านกรมธรรม์ของท่านอย่างละเอียดแล้วเก็บไว้ในที่ปลอดภัย",
        ),
        (  # invented wording ("within seven working days"), no digits to catch
            "Pay the premium.",
            "ชำระเบี้ยประกันภัย",
            "ชำระเบี้ยประกันภัยภายในเจ็ดวันทำการ",
        ),
    ],
    ids=["merged", "invented"],
)
def test_a_rewrite_well_over_its_draft_is_rejected_for_length(
    source: str, draft: str, rewrite: str
) -> None:
    assert _check(source, draft, rewrite) == GuardVerdict(accepted=False, reasons=(LENGTH_CHANGED,))


def test_a_short_draft_may_gain_a_polite_word() -> None:
    verdict = _check("Pay the premium.", "ชำระเบี้ยประกันภัย", "กรุณาชำระเบี้ยประกันภัยด้วย")
    assert verdict == GuardVerdict(accepted=True, reasons=())


def test_a_second_lost_placeholder_is_new_evidence() -> None:
    verdict = _check(
        "Dear {name}, we will send {name} a new card.",
        "เรียน {name} เราจะส่งบัตรใหม่ให้คุณ",  # one {name} already lost
        "เรียนคุณ เราจะส่งบัตรใหม่ให้คุณ",  # both lost
    )
    assert verdict == GuardVerdict(accepted=False, reasons=("format",))


def test_an_already_short_draft_made_shorter_fails_omission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    short = GateResult(
        gate="omission", passed=False, evidence=[GateEvidence(kind="short translation")]
    )
    _fake_runs(monkeypatch, _passing(but=short), _passing(but=short))
    assert _check("source", "draft", "drft").reasons == ("omission",)
    assert _check("source", "draft", "drafts").accepted  # not shorter: the same problem


def test_a_forbidden_variant_of_another_segments_term_is_rejected() -> None:
    verdict = _check(
        "The company is based in Bangkok.",
        "บริษัทตั้งอยู่ในกรุงเทพฯ",
        "บริษัทประกันตั้งอยู่ในกรุงเทพฯ",
        glossary=EN_TH_GLOSSARY,
        document_terms=[INSURER],  # the insurer is in the document's other sentence
    )
    assert verdict == GuardVerdict(accepted=False, reasons=(FORBIDDEN_USED,))


def test_a_term_folded_into_a_longer_glossary_term_is_lost() -> None:
    # The pipeline's post-check blanks the longer target term, so premium would be missed.
    premium = _term("premium", "premium", "เบี้ยประกันภัย")
    premium_rate = _term("premium rate", "premium rate", "อัตราเบี้ยประกันภัย")
    verdict = _check(
        "The rate of the premium depends on your age.",
        "อัตราของเบี้ยประกันภัยขึ้นอยู่กับอายุของท่าน",
        "อัตราเบี้ยประกันภัยขึ้นอยู่กับอายุของท่าน",
        terms=[premium],
        glossary=[premium, premium_rate],
    )
    assert verdict == GuardVerdict(accepted=False, reasons=(TERMS_LOST,))
