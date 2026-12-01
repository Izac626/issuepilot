"""로컬 임베딩 (fastembed, ONNX)

모델은 처음 한 번만 받아서 cache_dir에 저장하고 이슈 내용은 외부 전송 X
"""
from __future__ import annotations

from pathlib import Path


class FastEmbedEmbedder:
    def __init__(self, model_name: str, cache_dir: Path | None = None) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._model = None

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            from fastembed import TextEmbedding  # import가 느려서 사용할 때 로드

            self._model = TextEmbedding(
                self._model_name, cache_dir=str(self._cache_dir) if self._cache_dir else None)
        return [vector.tolist() for vector in self._model.embed(texts)]
