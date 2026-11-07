"""Fetch manifest documents into git-ignored ``data/raw/`` and pin their checksums.

A file already on disk is not fetched again, only hashed. Some publishers sit
behind bot protection; such files are downloaded by hand in a browser to the
manifest's ``raw_path`` and this step then just verifies them.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from parlance import __version__
from parlance.corpus.manifest import CorpusManifest, SourceFile

USER_AGENT = f"parlance/{__version__} (public test set builder)"
Status = Literal["downloaded", "present", "missing", "checksum_mismatch"]


@dataclass(frozen=True)
class FileStatus:
    doc_id: str
    lang: str
    path: Path
    status: Status
    detail: str = ""


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_url(url: str) -> bytes:
    response = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True)
    response.raise_for_status()
    return response.content


def sync_files(
    manifest: CorpusManifest,
    raw_dir: Path,
    fetch: Callable[[str], bytes] = fetch_url,
    pin: bool = True,
) -> list[FileStatus]:
    """Make sure every file exists under ``raw_dir``; pin missing checksums.

    With ``pin`` an empty ``sha256`` is filled in from the file on disk (the
    caller saves the manifest). A recorded checksum that does not match is
    reported and never overwritten.
    """
    statuses: list[FileStatus] = []
    for document in manifest.documents:
        for source_file in document.files:
            statuses.append(_sync_one(document.doc_id, source_file, raw_dir, fetch, pin))
    return statuses


def _sync_one(
    doc_id: str,
    source_file: SourceFile,
    raw_dir: Path,
    fetch: Callable[[str], bytes],
    pin: bool,
) -> FileStatus:
    path = raw_dir / source_file.raw_path
    status: Status = "present"
    if not path.exists():
        try:
            content = fetch(source_file.url)
        except (httpx.HTTPError, OSError) as exc:
            detail = f"download by hand from {source_file.url} ({type(exc).__name__})"
            return FileStatus(doc_id, source_file.lang, path, "missing", detail)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        status = "downloaded"
    actual = sha256_of(path)
    if source_file.sha256 is None:
        if pin:
            source_file.sha256 = actual
        return FileStatus(doc_id, source_file.lang, path, status, "checksum pinned")
    if source_file.sha256 != actual:
        detail = f"expected {source_file.sha256[:12]}, got {actual[:12]}"
        return FileStatus(doc_id, source_file.lang, path, "checksum_mismatch", detail)
    return FileStatus(doc_id, source_file.lang, path, status)
