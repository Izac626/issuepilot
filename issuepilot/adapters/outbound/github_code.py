"""저장소 파일 읽기. clone 없이 API로 기본 브랜치 최신 커밋 기준으로 읽기"""
from __future__ import annotations

from urllib.parse import quote

from github.Repository import Repository

MAX_FILE_BYTES = 200_000


class GitHubCodeReader:
    def __init__(self, repo: Repository) -> None:
        self._repo = repo
        self._sha: str | None = None

    def _head(self) -> str:
        if self._sha is None:
            self._sha = self._repo.get_branch(self._repo.default_branch).commit.sha
        return self._sha

    def list_files(self) -> list[str]:
        tree = self._repo.get_git_tree(self._head(), recursive=True).tree
        return [e.path for e in tree if e.type == "blob" and (e.size or 0) <= MAX_FILE_BYTES]

    def read(self, path: str) -> str:
        return self._repo.get_contents(path, ref=self._head()).decoded_content.decode("utf-8", errors="replace")

    def permalink(self, path: str, line: int) -> str:
        return f"https://github.com/{self._repo.full_name}/blob/{self._head()}/{quote(path)}#L{int(line)}"
