"""Helpers shared by the corpus tests."""

from parlance.corpus.manifest import CorpusManifest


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
