"""HashEmbedder: a deterministic, offline "bag of words" embedder.

NOT semantic: "car" and "automobile" are unrelated to it. Texts that share words are similar.
Use it for tests, demos and CI, never for production memory quality.
"""

import hashlib
import re

from agentforge.embeddings.base import BaseEmbedder

_WORD = re.compile(r"\w+", re.UNICODE)


class HashEmbedder(BaseEmbedder):
    def __init__(self, dimensions: int = 256, *, model_name: str = "hash-bow") -> None:
        self._dimensions = dimensions
        self.model_name = f"{model_name}-{dimensions}"

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * (self._dimensions or 256)
            for word in _WORD.findall(text.lower()):
                digest = hashlib.sha256(word.encode("utf-8")).digest()
                index = int.from_bytes(digest[:4], "big") % len(vec)
                vec[index] += 1.0 if digest[4] & 1 else -1.0  # signed hashing reduces collisions' bias
            out.append(vec)
        return out
