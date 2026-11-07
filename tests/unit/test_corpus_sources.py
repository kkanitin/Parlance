"""Source manifest validation and download / checksum pinning."""

import json
from pathlib import Path

import httpx
import pytest

from parlance.corpus.download import sha256_of, sync_files
from parlance.corpus.manifest import CorpusManifest
from tests.corpus_samples import manifest_for

# --- download -----------------------------------------------------------------


def test_sync_files_downloads_pins_and_detects_mismatch(tmp_path: Path) -> None:
    manifest = manifest_for({"doc-a": "test"})
    (tmp_path / "doc-a_th.pdf").write_bytes(b"saved by hand")
    fetched: list[str] = []

    def fetch(url: str) -> bytes:
        fetched.append(url)
        return b"english pdf"

    statuses = sync_files(manifest, tmp_path, fetch)
    assert [s.status for s in statuses] == ["downloaded", "present"]
    assert fetched == ["https://example.org/doc-a_en.pdf"]
    assert manifest.documents[0].file("th").sha256 == sha256_of(tmp_path / "doc-a_th.pdf")

    (tmp_path / "doc-a_en.pdf").write_bytes(b"changed")
    assert sync_files(manifest, tmp_path, fetch)[0].status == "checksum_mismatch"


def test_sync_files_reports_blocked_download(tmp_path: Path) -> None:
    def blocked(url: str) -> bytes:
        raise httpx.HTTPStatusError(
            "403", request=httpx.Request("GET", url), response=httpx.Response(403)
        )

    statuses = sync_files(manifest_for({"doc-a": "test"}), tmp_path, blocked)
    assert {s.status for s in statuses} == {"missing"}
    assert "download by hand" in statuses[0].detail


def test_manifest_requires_both_languages() -> None:
    data = json.loads(manifest_for({"doc-a": "test"}).model_dump_json())
    data["documents"][0]["files"][1]["lang"] = "en"
    with pytest.raises(ValueError, match="two different languages"):
        CorpusManifest.model_validate(data)
