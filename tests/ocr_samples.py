"""OCR boxes measured from real RapidOCR output on the document fixtures.

A fake engine replays them (tests/fakes.py: FakeOcrEngine), so layout and wiring are
tested offline on real geometry.
"""

from parlance.sources.ocr import OcrLine


def line(text: str, top: float, bottom: float, left: float, right: float) -> OcrLine:
    return OcrLine(text, left, top, right, bottom)


# ocr_en.jpg (200 dpi), in RapidOCR's order.
ENGLISH_PAGE = [
    line("Sample Motor Insurance Policy", 83, 154, 50, 808),
    line("Part A General Conditions", 178, 229, 52, 544),
    line("1.1 The insured must tell the insurer about any change of address.", 257, 306, 53, 1111),
    line("1.2 The insurer may cancel this policy by giving 15 days notice.", 331, 380, 52, 1059),
    line("Schedule of Benefits", 408, 451, 56, 434),
    line("Cover", 494, 544, 76, 186),
    line("Limit (THB)", 496, 544, 440, 638),
    line("1,000,000", 558, 612, 439, 603),
    line("Third-party liability", 564, 611, 79, 404),
    line("50,000", 623, 676, 438, 558),
    line("Medical expenses", 626, 677, 77, 369),
    line("This schedule forms part of the policy.", 710, 764, 52, 666),
]

# ocr_th.png (200 dpi): the money column has Latin zeros, as RapidOCR reads them, and
# the "(บาท)" of the header cell wraps onto a second line.
THAI_PAGE = [
    line("กรมธรรม์ประกันภัยรถยนต์ตัวอย่าง", 83, 146, 51, 755),
    line("หมวด ก เงื่อนไขทั่วไป", 173, 228, 53, 384),
    line("๑.๑ ผู้เอาประกันภัยต้องแจ้งการเปลี่ยนที่อยู่ให้ผู้รับประกันภัยทราบ", 250, 309, 49, 909),
    line("๑.๒ ผู้รับประกันภัยอาจบอกเลิกกรมธรรม์นี้โดยแจ้งล่วงหน้า ๑๕ วัน", 327, 378, 53, 915),
    line("ตารางผลประโยชน์", 403, 454, 55, 343),
    line("ความคุ้มครอง", 497, 545, 77, 277),
    line("วงเงิน", 497, 541, 505, 604),
    line("(บาท)", 535, 588, 505, 599),
    line("ความรับผิดต่อบุคคลภายนอก", 603, 649, 79, 472),
    line("๑,000,000", 609, 648, 508, 668),
    line("ค่ารักษาพยาบาล", 669, 712, 81, 303),
    line("๕0,000", 669, 718, 505, 625),
    line("ตารางนี้เป็นส่วนหนึ่งของกรมธรรม์", 754, 797, 55, 514),
]

# mixed_en.pdf page 2 (300 dpi): one line, boxed word by word.
ENDORSEMENT_WORDS = [
    line("Endorsement", 131, 199, 82, 472),
    line("THB", 132, 196, 1409, 1546),
    line("1", 133, 194, 464, 524),
    line("driver", 133, 197, 1164, 1350),
    line("for", 134, 194, 829, 928),
    line("5,000.", 135, 199, 1544, 1718),
    line("The", 136, 192, 515, 632),
    line("young", 137, 210, 968, 1163),
    line("is", 139, 188, 1352, 1408),
    line("excess", 142, 191, 643, 821),
    line("a", 150, 189, 932, 968),
]
ENDORSEMENT = "Endorsement 1 The excess for a young driver is THB 5,000."
