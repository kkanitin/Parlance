"""Build and fetch the public speech sample from Google FLEURS (PAR-92).

FLEURS (CC-BY 4.0) is people reading FLoRes-200 sentences aloud; the same sentence id
exists in every language. So for a sentence read in Thai, the human transcript is the
Thai sentence and the human reference translation is the English sentence with the same
id (and the reverse). The **test** split is used: it shares no sentence with the train
split, which the Thai default model (Thonburian Whisper) was fine-tuned on.

`choose_sample` is deterministic (seeded); `prepare_sample` writes ``sample.jsonl`` the
first time and afterwards only downloads and checks the audio it lists. Audio goes to a
git-ignored directory (``data/raw/fleurs``), never into the repository.
"""

import csv
import hashlib
import io
import random
import tarfile
from collections.abc import Callable
from pathlib import Path

import httpx

from parlance import __version__
from parlance.eval.speech import SpeechItem, load_speech_sample

FLEURS_REVISION = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"  # dataset commit, 2026-05-15
FLEURS_URL = "https://huggingface.co/datasets/google/fleurs/resolve/{revision}/data/{config}/{path}"
FLEURS_CONFIGS = {"th": "th_th", "en": "en_us"}  # FLEURS' own names for its subsets
SPLIT = "test"
ORIGIN = "Google FLEURS test split (CC-BY 4.0), read FLoRes-200 sentences"
REVIEW_STATUS = (
    "published human data, not re-reviewed by us: transcript = the FLoRes sentence the "
    "speaker read; reference = the FLoRes human translation of the same sentence"
)
DIRECTIONS = (("th", "en"), ("en", "th"))
PER_DIRECTION = 40
SEED = 92
USER_AGENT = f"parlance/{__version__} (speech sample builder)"

Log = Callable[[str], None]


def fleurs_url(lang: str, path: str) -> str:
    return FLEURS_URL.format(revision=FLEURS_REVISION, config=FLEURS_CONFIGS[lang], path=path)


def read_fleurs_tsv(text: str) -> dict[str, tuple[str, str]]:
    """FLEURS ``<split>.tsv`` -> {sentence id: (first recording's file, raw transcript)}."""
    csv.field_size_limit(10**7)
    rows: dict[str, tuple[str, str]] = {}
    for row in csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE):
        if len(row) >= 3:
            rows.setdefault(row[0], (row[1], row[2].strip()))
    return rows


def choose_sample(
    rows: dict[str, dict[str, tuple[str, str]]],
    *,
    per_direction: int = PER_DIRECTION,
    seed: int = SEED,
) -> list[SpeechItem]:
    """``per_direction`` sentences per direction, different sentences in each direction.

    ``rows`` is {language: read_fleurs_tsv(...)}. ``audio_sha256`` is left empty until
    the audio is fetched.
    """
    common = sorted(set.intersection(*(set(r) for r in rows.values())), key=int)
    needed = per_direction * len(DIRECTIONS)
    if len(common) < needed:
        raise ValueError(f"Only {len(common)} sentences in every language; need {needed}")
    chosen = random.Random(seed).sample(common, needed)  # noqa: S311 - seeded sampling
    items = []
    for index, (source, target) in enumerate(DIRECTIONS):
        for sentence in sorted(
            chosen[index * per_direction : (index + 1) * per_direction], key=int
        ):
            audio_file, transcript = rows[source][sentence]
            items.append(
                SpeechItem(
                    id=f"fleurs-{SPLIT}-{sentence}-{source}",
                    source_lang=source,
                    target_lang=target,
                    audio=f"{source}/{audio_file}",
                    audio_sha256="",
                    transcript=transcript,
                    reference=rows[target][sentence][1],
                    origin=ORIGIN,
                    review_status=REVIEW_STATUS,
                )
            )
    return items


def _get(url: str) -> httpx.Response:
    response = httpx.get(
        url, headers={"User-Agent": USER_AGENT}, timeout=600, follow_redirects=True
    )
    response.raise_for_status()
    return response


def _download(url: str, path: Path) -> None:
    """Stream a large file to ``path`` (via a partial file, so a failure leaves none)."""
    partial = path.with_suffix(path.suffix + ".partial")
    headers = {"User-Agent": USER_AGENT}
    with httpx.stream("GET", url, headers=headers, timeout=600, follow_redirects=True) as reply:
        reply.raise_for_status()
        with partial.open("wb") as out:
            for chunk in reply.iter_bytes(1 << 20):
                out.write(chunk)
    partial.replace(path)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_audio(items: list[SpeechItem], audio_dir: Path, log: Log) -> None:
    """Extract each item's WAV from FLEURS' split archive unless already on disk."""
    for lang in sorted({item.source_lang for item in items}):
        wanted = {
            Path(item.audio).name: audio_dir / item.audio
            for item in items
            if item.source_lang == lang and not (audio_dir / item.audio).is_file()
        }
        if not wanted:
            continue
        archive = audio_dir / "archives" / f"{lang}-{SPLIT}.tar.gz"
        if not archive.is_file():
            log(f"downloading FLEURS {lang} {SPLIT} audio (a few hundred MB) ...")
            archive.parent.mkdir(parents=True, exist_ok=True)
            _download(fleurs_url(lang, f"audio/{SPLIT}.tar.gz"), archive)
        with tarfile.open(archive) as tar:
            for member in tar:
                target = wanted.get(Path(member.name).name)
                if target is None or not member.isfile():
                    continue
                handle = tar.extractfile(member)
                if handle is not None:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(handle.read())
        missing = [name for name, path in wanted.items() if not path.is_file()]
        if missing:
            raise FileNotFoundError(f"Not in the FLEURS {lang} archive: {', '.join(missing)}")


def prepare_sample(sample_path: Path, audio_dir: Path, log: Log = print) -> list[SpeechItem]:
    """Write the sample (first time) and fetch and verify its audio."""
    if sample_path.is_file():
        items = load_speech_sample(sample_path)
        fetch_audio(items, audio_dir, log)
        for item in items:
            if _sha256(audio_dir / item.audio) != item.audio_sha256:
                raise ValueError(f"{item.audio}: checksum differs from {sample_path.name}")
        log(f"{len(items)} recordings present and verified in {audio_dir}")
        return items
    rows = {
        lang: read_fleurs_tsv(_get(fleurs_url(lang, f"{SPLIT}.tsv")).text)
        for lang in FLEURS_CONFIGS
    }
    items = choose_sample(rows)
    fetch_audio(items, audio_dir, log)
    items = [
        item.model_copy(update={"audio_sha256": _sha256(audio_dir / item.audio)}) for item in items
    ]
    sample_path.parent.mkdir(parents=True, exist_ok=True)
    sample_path.write_text(
        "".join(item.model_dump_json() + "\n" for item in items), encoding="utf-8"
    )
    log(f"wrote {sample_path} ({len(items)} recordings)")
    return items
