"""Text → vector. The schema fixes 384 dimensions (``vector(384)``).

* :class:`OpenAICompatibleEmbedder`: ``POST {base_url}/embeddings``. With Ollama this serves
  ``all-minilm`` (sentence-transformers all-MiniLM-L6-v2, 384 dimensions, ~46 MB), so semantic
  embeddings need no PyTorch install.
* :class:`HashingEmbedder`: a **test double**, not a semantic model. It hashes words and word
  pairs into 384 buckets (the "hashing trick"). Similar wording gives similar vectors, synonyms do
  not. Its numbers must never be reported as vector-search quality.
"""

import hashlib
import itertools
import json
import math
import re
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Protocol

from app.models.governance import EMBEDDING_DIM


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class EmbeddingError(Exception):
    pass


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector] if norm else vector


class HashingEmbedder:
    name = "hashing-384 (test double)"
    dim = EMBEDDING_DIM

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out = []
        for text in texts:
            words = re.findall(r"[a-z0-9]+", text.lower())
            vector = [0.0] * self.dim
            for feature in [*words, *(f"{a} {b}" for a, b in itertools.pairwise(words))]:
                digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
                bucket = int.from_bytes(digest[:4], "little") % self.dim
                vector[bucket] += 1.0 if digest[4] % 2 else -1.0
            out.append(_normalize(vector))
        return out


class OpenAICompatibleEmbedder:
    def __init__(self, *, base_url: str, model: str, api_key: str = "",
                 timeout: float = 60.0, batch_size: int = 32) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.name = f"{model} via {self.base_url}"
        self.dim = EMBEDDING_DIM
        self._api_key = api_key
        self.timeout = timeout
        self.batch_size = batch_size

    def _post(self, texts: Sequence[str]) -> list[list[float]]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/embeddings", method="POST", headers=headers,
            data=json.dumps({"model": self.model, "input": list(texts)}).encode())
        try:
            # B310 (file: and custom schemes): Settings accepts only http(s), _only_web_addresses
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # nosec B310
                payload = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise EmbeddingError(f"embedding call failed: {exc}") from exc
        rows = sorted(payload.get("data", []), key=lambda d: d.get("index", 0))
        vectors = [list(map(float, row["embedding"])) for row in rows]
        if len(vectors) != len(texts):
            raise EmbeddingError(f"asked for {len(texts)} embeddings, got {len(vectors)}")
        if any(len(v) != self.dim for v in vectors):
            raise EmbeddingError(f"model {self.model} does not return {self.dim} dimensions")
        return vectors

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            out.extend(self._post(texts[start:start + self.batch_size]))
        return out
