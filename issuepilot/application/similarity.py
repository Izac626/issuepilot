"""유사 이슈 검색. 기존 이슈를 임베딩해서 새이슈와 가까운 것을 뽑기

여기서는 후보까지만 뽑고 실제 중복인지는 분류 단계에서 LLM이 본문을 확인하고 판정
유사도만으로는 주제만 같은 이슈랑 중복 판단이 불가능
"""
from __future__ import annotations

import math

from ..domain.models import IssueInput, SimilarIssue
from .ports import Embedder, IssueCatalog


def issue_text(title: str, body: str, max_chars: int) -> str:
    return f"{title}\n{body}"[:max_chars]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class EmbeddingSimilarityFinder:
    def __init__(self, catalog: IssueCatalog, embedder: Embedder, *, top_k: int = 3,
                 min_similarity: float = 0.30, pool_size: int = 100,
                 max_chars: int = 1000, excerpt_chars: int = 500) -> None:
        self._catalog = catalog
        self._embedder = embedder
        self._top_k = top_k
        self._min_similarity = min_similarity
        self._pool_size = pool_size
        self._max_chars = max_chars
        self._excerpt_chars = excerpt_chars

    def find_similar(self, issue: IssueInput) -> list[SimilarIssue]:
        # 중복은 먼저 올라온 이슈를 가리켜야 해서 번호가 앞선 이슈만 확인 (재분석 때도 동일)
        existing = [e for e in self._catalog.list_existing(issue.number, self._pool_size)
                    if e.number < issue.number]
        if not existing:
            return []
        texts = [issue_text(issue.title, issue.body, self._max_chars)]
        texts += [issue_text(e.title, e.body, self._max_chars) for e in existing]
        query, *vectors = self._embedder.embed(texts)
        scored = sorted(((cosine(query, v), e) for v, e in zip(vectors, existing, strict=True)),
                        key=lambda pair: (-pair[0], pair[1].number))
        return [
            SimilarIssue(number=e.number, title=e.title, similarity=round(min(max(sim, 0.0), 1.0), 4),
                         state=e.state, excerpt=e.body[:self._excerpt_chars])
            for sim, e in scored[:self._top_k] if sim >= self._min_similarity
        ]
