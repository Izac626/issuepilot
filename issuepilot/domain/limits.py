"""실행 한도와 작성자 신뢰 규칙. 외부 입출력 없음.

공개 저장소에서는 누구나 이슈를 올려 LLM 호출을 일으킬 수 있다. 저장소 전체의 시간당 실행 수와
외부 작성자 한 명의 하루 이슈 수에 상한을 두어 비용을 묶는다.
"""
from __future__ import annotations

from dataclasses import dataclass

TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def is_trusted(author_association: str) -> bool:
    """저장소 소유자·조직 구성원·협력자인가. 그 밖은 외부 작성자로 본다."""
    return author_association in TRUSTED_ASSOCIATIONS


@dataclass(frozen=True)
class RunLimits:
    max_runs_per_hour: int = 30           # 저장소 전체. 0이면 제한 없음
    max_issues_per_author_per_day: int = 10   # 외부 작성자 1명. 0이면 제한 없음

    def exceeded(self, runs_last_hour: int, author_issues_last_day: int, author_association: str) -> str | None:
        """한도를 넘었으면 사유를, 아니면 None을 돌려준다. 지금 처리하려는 이슈는 세지 않은 값을 받는다."""
        if self.max_runs_per_hour and runs_last_hour >= self.max_runs_per_hour:
            return f"최근 1시간 실행 {runs_last_hour}건 (상한 {self.max_runs_per_hour})"
        if (self.max_issues_per_author_per_day and not is_trusted(author_association)
                and author_issues_last_day >= self.max_issues_per_author_per_day):
            return f"작성자의 최근 24시간 이슈 {author_issues_last_day}건 (상한 {self.max_issues_per_author_per_day})"
        return None
