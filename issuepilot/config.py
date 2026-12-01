"""실행 설정. 환경 변수는 여기서만 읽기"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT = PACKAGE_DIR.parent
load_dotenv(ROOT / ".env")

ALLOWED_EFFORTS = {"low", "medium", "high"}


@dataclass(frozen=True)
class Settings:
    model: str = "claude-opus-5-5"
    effort: str = "low"
    max_retries: int = 2
    max_output_tokens: int = 4000   # 실측 최대 400 정도. 긴 출력을 유도하는 이슈 대비용
    # 길이 상한. 넘으면 자르고 코멘트에 표시
    max_title_chars: int = 300
    max_body_chars: int = 8000
    max_similar_excerpt_chars: int = 500
    log_path: Path = ROOT / "data" / "pilot_log.jsonl"
    # 유사 이슈 검색. 임계값 근거: docs/experiment_log.md 실험 #2
    embed_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embed_cache_dir: Path = ROOT / ".cache" / "fastembed"
    similar_top_k: int = 3
    similar_min_similarity: float = 0.30
    similar_pool_size: int = 100
    # 버그 이슈에서 코드를 읽을지 여부. 코드가 API로 전송되기 때문에 기본은 OFF
    inspect_code: bool = False
    # 실행 한도. 0이면 제한 없음
    max_runs_per_hour: int = 30
    max_issues_per_author_per_day: int = 10

    @property
    def has_api_key(self) -> bool:
        return bool(os.environ.get("ANTHROPIC_API_KEY"))


def load_settings() -> Settings:
    effort = os.environ.get("PILOT_EFFORT", "low")
    if effort not in ALLOWED_EFFORTS:
        raise SystemExit(f"PILOT_EFFORT는 {sorted(ALLOWED_EFFORTS)} 중 하나여야 합니다: {effort!r}")
    inspect = os.environ.get("PILOT_INSPECT_CODE", "false").strip().lower()
    if inspect not in {"true", "false", ""}:
        raise SystemExit(f"PILOT_INSPECT_CODE는 true 또는 false여야 합니다: {inspect!r}")
    limits = {}
    for field, env in (("max_runs_per_hour", "PILOT_MAX_RUNS_PER_HOUR"),
                       ("max_issues_per_author_per_day", "PILOT_MAX_ISSUES_PER_AUTHOR_PER_DAY")):
        raw = os.environ.get(env, "").strip()
        if raw:
            if not raw.isascii() or not raw.isdigit() or len(raw) > 6:
                raise SystemExit(f"{env}는 0 이상의 정수여야 합니다: {raw!r}")
            limits[field] = int(raw)
    cache_dir = os.environ.get("PILOT_EMBED_CACHE")
    return Settings(
        model=os.environ.get("PILOT_MODEL", "claude-opus-5-5"), effort=effort, inspect_code=inspect == "true", **limits,
        **({"embed_cache_dir": Path(cache_dir)} if cache_dir else {}),
    )
