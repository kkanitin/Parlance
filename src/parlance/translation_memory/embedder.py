"""Text embedders for translation-memory search."""

import hashlib
import math
import threading
from typing import Protocol

from parlance.db import EMBEDDING_DIM


class Embedder(Protocol):
    """Maps texts to fixed-size dense vectors."""

    name: str  # stored with each vector; search only compares vectors from the same embedder
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]:
        """One unit-length vector per input text."""
        ...


class HashingEmbedder:
    """Deterministic stand-in for tests and DB wiring: not semantically meaningful.

    Hashes character trigrams into ``dim`` buckets, so identical texts get
    identical vectors and near-identical texts get similar ones.
    """

    name = "hashing-trigram"

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        padded = f"  {text.casefold()}  "
        for i in range(len(padded) - 2):
            digest = hashlib.blake2b(padded[i : i + 3].encode(), digest_size=8).digest()
            vector[int.from_bytes(digest, "little") % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


class EmbedderUnavailableError(RuntimeError):
    """The configured embedder needs an optional extra that is not installed."""


class BGEM3Embedder:
    """BAAI/bge-m3 dense embeddings (1024-d). Needs ``uv sync --extra embed`` (torch)."""

    dim = EMBEDDING_DIM

    def __init__(self, model_name: str = "BAAI/bge-m3") -> None:
        try:
            from FlagEmbedding import BGEM3FlagModel  # noqa: PLC0415  (heavy, optional)
        except ImportError as exc:
            raise EmbedderUnavailableError(
                "The bge-m3 embedder needs the `embed` extra: run `uv sync --extra embed`, "
                "or set PARLANCE_EMBEDDER=hashing"
            ) from exc

        self.name = model_name
        self._model = BGEM3FlagModel(model_name, use_fp16=False)
        # Hugging Face fast tokenizers fail ("Already borrowed") when two threads use one
        # at once, as a concurrent eval run would (PAR-53); embedding is cheap next to the
        # model call, so calls take turns.
        self._lock = threading.Lock()

    def embed(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            output = self._model.encode(texts, return_dense=True)
        return [list(map(float, row)) for row in output["dense_vecs"]]


def build_embedder(name: str) -> Embedder:
    """Embedder for a ``PARLANCE_EMBEDDER`` value."""
    if name == "hashing":
        return HashingEmbedder()
    if name == "bge-m3":
        return BGEM3Embedder()
    raise ValueError(f"Unknown embedder {name!r}; choose 'hashing' or 'bge-m3'")
