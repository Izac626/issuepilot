"""실행 한도, 작성자 신뢰 여부

공개 저장소는 누구나 이슈를 올려서 LLM 호출을 발생시킬 수 있음
저장소 전체 시간당 횟수와 외부 작성자 1명의 하루 이슈 수에 상한을 두고 비용 제한
"""
from __future__ import annotations

from dataclasses import dataclass

TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def is_trusted(author_association: str) -> bool:
    """저장소 소유자, 조직 멤버, 협력자면 True. 나머지는 외부인"""
    return author_association in TRUSTED_ASSOCIATIONS


@dataclass(frozen=True)
class RunLimits:
    max_runs_per_hour: int = 30           # 저장소 전체 기준. 0이면 무제한
    max_issues_per_author_per_day: int = 10   # 외부 작성자 1명 기준. 0이면 무제한

    def exceeded(self, runs_last_hour: int, author_issues_last_day: int, author_association: str) -> str | None:
        """한도 초과면 사유, 아니면 None. 현재 처리 중인 이슈는 제외하고 센 값을 사용"""
        if self.max_runs_per_hour and runs_last_hour >= self.max_runs_per_hour:
            return f"최근 1시간 실행 {runs_last_hour}건 (상한 {self.max_runs_per_hour})"
        if (self.max_issues_per_author_per_day and not is_trusted(author_association)
                and author_issues_last_day >= self.max_issues_per_author_per_day):
            return f"작성자의 최근 24시간 이슈 {author_issues_last_day}건 (상한 {self.max_issues_per_author_per_day})"
        return None
