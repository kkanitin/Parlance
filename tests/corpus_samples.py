"""Synthetic notification text and helpers shared by the corpus tests."""

from collections.abc import Callable
from pathlib import Path

from parlance.corpus.alignment import NOTIFICATION_FORMATS, ParsedDocument, parse_document
from parlance.corpus.manifest import CorpusManifest, SourceFile
from parlance.models import GlossaryTerm

EN_LINES = [
    "[Translation]",
    "Page 1 of 2",
    "Notification of the Insurance Commission",
    "Re: Payment of Indemnity, B.E. 2566 (2023)",
    "Clause 1 This Notification shall be called the Notification on Payment of",
    "Indemnity, B.E. 2566 (2023).",
    "Clause 2 This Notification shall take effect from the date following its publication.",
    "Chapter 1",
    "General Provisions",
    "Clause 3 The insurer shall pay indemnity to the insured within 15 days after",
    "receiving the documents, except as provided in Clause 4 (1) below.",
    "Clause 4 The insurer may extend the period in the following cases:",
    "(1) the claim is suspected to be insurance fraud;",
    "[Translation]",
    "Page 2 of 2",
    "(2) the insured has not delivered the documents.",
    "Notified on 24 January B.E. 2566 (2023)",
    "Chairman of the Insurance Commission",
]

TH_LINES = [
    "ประกาศคณะกรรมการกำกับและส่งเสริมการประกอบธุรกิจประกันภัย",
    "เรื่อง การชดใช้ค่าสินไหมทดแทน พ.ศ. ๒๕๖๖",
    "ข้อ ๑ ประกาศนี้เรียกว่า ประกาศว่าด้วยการชดใช้ค่าสินไหม",
    "ทดแทน พ.ศ. ๒๕๖๖",
    "ข้อ ๒ ประกาศนี้ให้ใช้บังคับตั้งแต่วันถัดจากวันประกาศเป็นต้นไป",
    "- ๒ -",
    "หมวด ๑",
    "บททั่วไป",
    "ข้อ ๓ ผู้รับประกันภัยต้องชดใช้ค่าสินไหมทดแทนให้แก่ผู้เอาประกันภัยภายใน ๑๕ วัน ",
    "นับแต่ได้รับเอกสาร เว้นแต่กรณีตามข้อ ๔ (๑)",
    "ข้อ ๔ ผู้รับประกันภัยอาจขยายระยะเวลาได้ในกรณีดังต่อไปนี้",
    "(๑) มีเหตุสงสัยว่าเป็นการฉ้อฉลประกันภัย",
    "(๒) ผู้เอาประกันภัยยังไม่ได้ส่งเอกสาร",
    "ประกาศ ณ วันที่ ๒๔ มกราคม พ.ศ. ๒๕๖๖",
]

GLOSSARY = [
    GlossaryTerm(
        term_id="pub-001",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        source_term="insured",
        target_term="ผู้เอาประกันภัย",
    ),
    GlossaryTerm(
        term_id="pub-002",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        source_term="insurer",
        target_term="ผู้รับประกันภัย",
    ),
    GlossaryTerm(  # in the source of clause 4 (2) but deliberately not in its reference
        term_id="pub-003",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        source_term="documents",
        target_term="เอกสารหลักฐาน",
    ),
]


def parse(lang: str, lines: list[str]) -> ParsedDocument:
    return parse_document(lines, NOTIFICATION_FORMATS[lang])


def manifest_for(splits: dict[str, str]) -> CorpusManifest:
    return CorpusManifest.model_validate(
        {
            "dataset": "test-set",
            "version": "0.0",
            "domain": "insurance",
            "languages": ["en", "th"],
            "documents": [
                {
                    "doc_id": doc_id,
                    "title": doc_id,
                    "publisher": "Synthetic",
                    "published": "2023-01-24",
                    "licence": "synthetic test data",
                    "split": split,
                    "retrieved": "2026-11-07",
                    "files": [
                        {
                            "lang": "en",
                            "url": f"https://example.org/{doc_id}_en.pdf",
                            "raw_path": f"{doc_id}_en.pdf",
                            "official": False,
                        },
                        {
                            "lang": "th",
                            "url": f"https://example.org/{doc_id}_th.pdf",
                            "raw_path": f"{doc_id}_th.pdf",
                            "official": True,
                        },
                    ],
                }
                for doc_id, split in splits.items()
            ],
        }
    )


def reader(texts: dict[str, list[str]]) -> Callable[[Path, SourceFile], list[str]]:
    """Line reader for `build_corpus` that serves texts by file name instead of PDFs."""
    return lambda path, _source_file: texts[path.name]
