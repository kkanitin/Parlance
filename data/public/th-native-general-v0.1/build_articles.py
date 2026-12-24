"""Build `articles.json`: paragraphs of Thai Wikipedia articles written natively in Thai.

PAR-231 (epic PAR-230). Each article is fetched at a pinned revision (`oldid`), so a rerun
gives the same text. Paragraphs are chosen by rule, not by eye, then a seeded sample:

- body prose only: top-level paragraphs, before the references and "see also" sections;
- 150 to 600 characters once footnote marks are removed (the statute en→th references
  this set is compared with have a median of 188 and a quartile range of 71 to 283);
- no verse or line-broken quotation (a line break inside the paragraph);
- mostly Thai: at most 10% Latin letters;
- not a lead-in to a list or a quotation the paragraph does not hold (ending in เช่น,
  ดังนี้, ว่า and the like);
- no royal or monarchy vocabulary (`ROYAL_WORDS`: kings and reigns, royal titles and
  ranks, royal-register words), as in `lyrics-native-v0.1`;
- no repeat: a paragraph whose first SAME_OPENING characters open an earlier one (an
  article's lead is often repeated in a section) is left out;
- then at most PER_ARTICLE paragraphs per article, drawn with SEED and kept in the
  article's order.

Run it by hand (it needs the network; tests never run it):

    uv run python -I data/public/th-native-general-v0.1/build_articles.py

Then rebuild the forward set: `uv run parlance dataset round-trip-forward
data/public/th-native-general-v0.1/articles.json`.
"""

import json
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "articles.json"
API = "https://th.wikipedia.org/w/api.php?"
USER_AGENT = "parlance-dataset-builder/0.1 (research; one-off fetch of pinned revisions)"
SEED = 20261221
PER_ARTICLE = 6
MIN_CHARS, MAX_CHARS = 150, 600
MAX_LATIN_SHARE = 0.10
SAME_OPENING = 60  # characters: a paragraph opening like an earlier one repeats it
LICENCE = "CC BY-SA 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
# Sections after which nothing is body prose.
STOP_HEADINGS = ("อ้างอิง", "เชิงอรรถ", "ดูเพิ่ม", "แหล่งข้อมูลอื่น", "บรรณานุกรม", "หนังสืออ่านเพิ่ม")
LEAD_INS = ("เช่น", "ดังนี้", "ต่อไปนี้", "ว่า", "คือ", "ได้แก่", ":")
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta"}
VOID_TAGS |= {"param", "source", "track", "wbr"}
# Royal and monarchy vocabulary: a paragraph that names a king, a reign, a royal title or
# rank, or uses a royal-register (ราชาศัพท์) word is left out, so the return leg is never
# asked to produce royal register. Substrings, so they over-match on purpose (ทรง also
# leaves out ทรงผม "hairstyle"): a paragraph wrongly left out costs nothing.
ROYAL_WORDS = (
    # kings, reigns and the monarchy
    *("พระบาทสมเด็จ", "สมเด็จ", "พระบรม", "พระราช", "ในหลวง", "กษัตริย์", "จักรพรรดิ"),
    *("พระเจ้า", "รัช", "ราชวงศ์", "ราชสำนัก", "ราชินี", "ราชา", "พระนคร", "บรม"),
    # royal titles and ranks
    *("เจ้าฟ้า", "พระองค์เจ้า", "หม่อม", "ม.จ.", "ม.ร.ว.", "ม.ล.", "กรมหมื่น", "กรมหลวง"),
    *("กรมขุน", "กรมพระ", "พระนาง", "เจ้าจอม", "พระชายา", "พระโอรส", "พระธิดา", "พระอนุชา"),
    # royal-register verbs, pronouns and nouns
    *("ทรง", "พระองค์", "เสด็จ", "โปรดเกล้า", "ทูล", "ถวาย", "ประทาน", "สวรรคต"),
    *("สิ้นพระชนม์", "พระที่นั่ง", "พระตำหนัก", "ตำหนัก", "ประสูติ", "ประชวร", "บรรทม"),
    *("เสวย", "ทอดพระเนตร", "รับสั่ง", "ตรัส"),
)
# The reign as an abbreviation: ร.5, ร. 9.
ROYAL_PATTERN = re.compile(r"ร\.\s?\d")

# id, title, pinned revision, and why it is native Thai (checked on 2026-12-21: no
# translation template in the wikitext, the first revision was written in Thai, and the
# English article, where there is one, is far shorter, so the Thai cannot be its translation).
ARTICLES: list[tuple[str, str, int, str]] = [
    (
        "th-wikipedia-toilets-in-thailand",
        "ส้วมในประเทศไทย",
        13411583,
        "No English Wikipedia article exists; first revision (2007) written in Thai.",
    ),
    (
        "th-wikipedia-luk-thung",
        "เพลงลูกทุ่ง",
        13416542,
        "Thai article 110 KB against 12 KB in English; first revision (2007) written in Thai.",
    ),
    (
        "th-wikipedia-siam-square",
        "สยามสแควร์",
        13456624,
        "Thai article 102 KB against 14 KB in English; first revision (2005) written in Thai.",
    ),
    (
        "th-wikipedia-phetphra-uma",
        "เพชรพระอุมา",
        13376501,
        "Thai article 93 KB against 9 KB in English; first revision (2006) written in Thai.",
    ),
    (
        "th-wikipedia-mitr-chaibancha",
        "มิตร ชัยบัญชา",
        13327311,
        "Thai article 108 KB against 15 KB in English; first revision (2006) written in Thai.",
    ),
    (
        "th-wikipedia-sunthorn-phu",
        "พระสุนทรโวหาร (ภู่)",
        13398693,
        "Thai article 147 KB against 10 KB in English; first revision (2005) written in Thai.",
    ),
    (
        "th-wikipedia-love-of-siam",
        "รักแห่งสยาม",
        13468308,
        "Thai article 133 KB against 25 KB in English; first revision (2007) written in Thai.",
    ),
    (
        "th-wikipedia-cinema-of-thailand",
        "ภาพยนตร์ไทย",
        13374428,
        "Thai article 174 KB against 72 KB in English; first revision (2007) written in Thai.",
    ),
]


class _Paragraphs(HTMLParser):
    """Top-level <p> text of a parsed article, up to the first stop heading."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.paragraphs: list[str] = []
        self._depth = 0  # depth inside .mw-parser-output
        self._in_p = False
        self._skip = 0  # inside a footnote mark, an edit link or a style block
        self._heading: list[str] | None = None
        self._stopped = False
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = (dict(attrs).get("class") or "").split()
        if self._depth == 0:
            if tag == "div" and "mw-parser-output" in classes:
                self._depth = 1
            return
        void = tag in VOID_TAGS
        self._depth += 0 if void else 1
        if (
            self._skip
            or tag in {"style", "script"}
            or {"reference", "mw-editsection"} & set(classes)
        ):
            self._skip += 0 if void else 1
            return
        if tag == "h2":
            self._heading = []
        elif tag == "p" and self._depth == 2 and not self._stopped:
            self._in_p, self._text = True, []
        elif tag == "br" and self._in_p:
            self._text.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._depth == 0:
            return
        if tag in VOID_TAGS:
            return
        self._depth -= 1
        if self._skip:
            self._skip -= 1
            return
        if tag == "h2" and self._heading is not None:
            heading = "".join(self._heading).strip()
            if any(heading.startswith(stop) for stop in STOP_HEADINGS):
                self._stopped = True
            self._heading = None
        elif tag == "p" and self._in_p:
            self._in_p = False
            self.paragraphs.append("".join(self._text))

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._heading is not None:
            self._heading.append(data)
        elif self._in_p:
            self._text.append(data)


def _get(params: dict[str, str]) -> dict[str, object]:
    for wait in (2, 20, 60, 120):
        time.sleep(wait)
        request = urllib.request.Request(  # noqa: S310 - API is a fixed https URL
            API + urllib.parse.urlencode(params), headers={"User-Agent": USER_AGENT}
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
                return json.load(response)  # type: ignore[no-any-return]
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
    raise SystemExit("Wikipedia kept answering 429 Too Many Requests; try again later")


def _clean(text: str) -> str:
    text = re.sub(r"\[\s*(?:\d+|[ก-ฮ]|ต้องการอ้างอิง|ไม่ปรากฏ[^\]]*)\s*\]", "", text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return text.strip()


def _keep(paragraph: str) -> bool:
    if "\n" in paragraph or not MIN_CHARS <= len(paragraph) <= MAX_CHARS:
        return False
    if paragraph.endswith(LEAD_INS):
        return False
    latin = sum(1 for ch in paragraph if ch.isascii() and ch.isalpha())
    if latin / len(paragraph) > MAX_LATIN_SHARE:
        return False
    if ROYAL_PATTERN.search(paragraph):
        return False
    return not any(word in paragraph for word in ROYAL_WORDS)


def _unrepeated(paragraphs: list[str]) -> list[str]:
    """``paragraphs`` without those that open the way an earlier one does."""
    seen: set[str] = set()
    kept = []
    for paragraph in paragraphs:
        if (opening := paragraph[:SAME_OPENING]) not in seen:
            seen.add(opening)
            kept.append(paragraph)
    return kept


def main() -> None:
    rng = random.Random(SEED)  # noqa: S311 - seeded, reproducible sampling; not security
    retrieved = datetime.now(UTC).date().isoformat()
    articles = []
    for article_id, title, revision_id, evidence in ARTICLES:
        parsed = _get(
            {
                "action": "parse",
                "oldid": str(revision_id),
                "prop": "text",
                "format": "json",
                "formatversion": "2",
            }
        )
        page = parsed["parse"]
        if not isinstance(page, dict):
            raise SystemExit(f"{title}: unexpected API answer")
        reader = _Paragraphs()
        reader.feed(str(page["text"]))
        candidates = _unrepeated([p for p in (_clean(p) for p in reader.paragraphs) if _keep(p)])
        chosen = sorted(rng.sample(range(len(candidates)), min(PER_ARTICLE, len(candidates))))
        quoted = urllib.parse.quote(title.replace(" ", "_"))
        page_url = f"https://th.wikipedia.org/w/index.php?title={quoted}"
        articles.append(
            {
                "id": article_id,
                "lang": "th",
                "title": title,
                "source_url": f"{page_url}&oldid={revision_id}",
                "revision_id": revision_id,
                "retrieved": retrieved,
                "licence": LICENCE,
                "licence_url": LICENCE_URL,
                "attribution": "Thai Wikipedia contributors; the authors are listed in the "
                f"page history: {page_url}&action=history",
                "written_natively": evidence,
                "editorial_note": "Footnote marks removed and spaces collapsed; otherwise as "
                "the revision renders it.",
                "paragraphs": [candidates[i] for i in chosen],
            }
        )
        print(f"{article_id}: {len(candidates)} paragraphs kept by rule, {len(chosen)} drawn")
    native = {
        "dataset": "th-native-general",
        "version": "0.1",
        "domain": "general",
        "languages": ["en", "th"],
        "review": "unreviewed",
        "articles": articles,
    }
    OUT.write_text(
        json.dumps(native, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{OUT}: {sum(len(a['paragraphs']) for a in articles)} paragraphs")  # type: ignore[arg-type]


if __name__ == "__main__":
    sys.exit(main())
