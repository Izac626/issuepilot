"""코드 확인 규칙. 읽어도 되는 파일인지, LLM이 고른 파일과 위치가 실제로 존재하는지 확인"""
from __future__ import annotations

import re

from .models import CodeFile, CodeFinding, RawInspection

MAX_LISTED_PATHS = 200     # LLM에 보여 줄 파일 목록 최대 개수
MAX_FILES = 5
MAX_FILE_CHARS = 6000
MAX_FINDINGS = 3

SOURCE_EXTENSIONS = frozenset({
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".java", ".kt", ".go", ".rb", ".php", ".rs", ".c", ".h",
    ".cc", ".cpp", ".hpp", ".cs", ".swift", ".scala", ".sql", ".sh", ".html", ".css", ".scss", ".vue", ".svelte",
})
# 확장자가 소스여도 비밀 값이 있을 만한 파일은 제외
_SENSITIVE = re.compile(r"(^|/)(\.env|secrets?|credentials?|id_rsa)[^/]*$|\.(pem|key|p12|pfx)$", re.IGNORECASE)
_SKIPPED_DIRS = re.compile(r"(^|/)(node_modules|vendor|dist|build|__pycache__|\.[^/]+)/")


def is_readable(path: str) -> bool:
    dot = path.rfind(".")
    if dot == -1 or path[dot:].lower() not in SOURCE_EXTENSIONS:
        return False
    if path.endswith((".min.js", ".min.css")):
        return False
    return not (_SENSITIVE.search(path) or _SKIPPED_DIRS.search(path))


def candidate_paths(all_paths: list[str], affected_dirs: list[str]) -> list[str]:
    """영향 폴더 아래의 읽어도 되는 소스 파일. 폴더 순서 유지"""
    found: list[str] = []
    for directory in affected_dirs:
        prefix = directory.rstrip("/") + "/"
        found += [p for p in sorted(all_paths) if p.startswith(prefix) and is_readable(p) and p not in found]
    return found[:MAX_LISTED_PATHS]


def pick(selected: list[str], candidates: list[str]) -> list[str]:
    """LLM이 고른 경로 중 후보에 실제로 있는 것만 사용"""
    allowed = set(candidates)
    return [p for p in dict.fromkeys(selected) if p in allowed][:MAX_FILES]


def number_lines(path: str, content: str) -> CodeFile:
    """글자 수 상한까지 자르고 줄 번호 추가. 중간에 잘린 마지막 줄은 제외"""
    clipped = content[:MAX_FILE_CHARS]
    lines = clipped.split("\n")
    if len(content) > MAX_FILE_CHARS and len(lines) > 1:
        lines = lines[:-1]
    return CodeFile(path=path, lines=len(lines),
                    content="\n".join(f"{n}| {line}" for n, line in enumerate(lines, 1)))


def validate(raw: RawInspection, files: list[CodeFile]) -> list[CodeFinding]:
    """읽은 파일의 실제 줄 범위 안인 위치만 통과"""
    line_counts = {f.path: f.lines for f in files}
    seen: set[tuple[str, int]] = set()
    out: list[CodeFinding] = []
    for f in raw.findings:
        key = (f.path, f.line)
        if f.path not in line_counts or not 1 <= f.line <= line_counts[f.path] or key in seen:
            continue
        seen.add(key)
        out.append(CodeFinding(path=f.path, line=f.line, note=f.note))
    return out[:MAX_FINDINGS]
