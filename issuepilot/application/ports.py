"""포트 모음. 유스케이스는 여기 Protocol만 사용하고 실제 구현은 adapters에 위치"""
from __future__ import annotations

from typing import Protocol

from ..domain.models import (
    AssigneeRecommendation,
    ClassifierUsage,
    CodeFile,
    CodeInspectionResult,
    ExistingIssue,
    FileSelection,
    IssueInput,
    PilotResult,
    RawClassification,
    RawInspection,
    RepoContext,
    ReportInsights,
    ReportIssue,
    SimilarIssue,
)


class IssueTracker(Protocol):
    def fetch(self, issue_number: int) -> tuple[IssueInput, RepoContext]: ...
    def add_labels(self, issue_number: int, labels: list[str]) -> None: ...
    def upsert_comment(self, issue_number: int, body: str, marker: str) -> None:
        """marker가 있는 코멘트가 있으면 수정하고 없으면 새로 작성"""
        ...


class IssueClassifier(Protocol):
    """이슈 분류 (LLM). 실패하면 ClassificationFailed"""

    def classify(self, issue: IssueInput, ctx: RepoContext,
                 similar: list[SimilarIssue]) -> tuple[RawClassification, ClassifierUsage]: ...


class SimilarIssueFinder(Protocol):
    def find_similar(self, issue: IssueInput) -> list[SimilarIssue]: ...


class IssueCatalog(Protocol):
    """기존 이슈 목록. 최신순"""

    def list_existing(self, exclude_number: int, limit: int) -> list[ExistingIssue]: ...


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class ContributionHistory(Protocol):
    def commit_counts(self, path: str) -> dict[str, int]:
        """폴더의 최근 커밋 수. {작성자: 건수}"""
        ...

    def open_issue_counts(self) -> dict[str, int]:
        """열린 이슈 담당 수. {담당자: 건수}"""
        ...


class AssigneeRecommender(Protocol):
    def recommend(self, affected_paths: list[str]) -> AssigneeRecommendation | None: ...


class CodeReader(Protocol):
    """저장소 소스 파일 읽기 전용"""

    def list_files(self) -> list[str]: ...
    def read(self, path: str) -> str: ...
    def permalink(self, path: str, line: int) -> str:
        """읽은 커밋 기준 고정 링크"""
        ...


class CodeAnalyst(Protocol):
    """이슈와 코드 대조 (LLM). 실패하면 ClassificationFailed"""

    def select_files(self, issue: IssueInput, paths: list[str]) -> tuple[FileSelection, ClassifierUsage]: ...
    def locate(self, issue: IssueInput, files: list[CodeFile]) -> tuple[RawInspection, ClassifierUsage]: ...


class CodeInspector(Protocol):
    def inspect(self, issue: IssueInput, affected_paths: list[str]) -> CodeInspectionResult | None: ...


class UsageMeter(Protocol):
    """최근 실행 횟수 확인. 한도 체크용"""

    def runs_in_last_hour(self, marker: str) -> int:
        """최근 1시간 동안 새로 단 분석 코멘트 수"""
        ...

    def issues_by_author_in_last_day(self, author: str, exclude_number: int) -> int: ...


class ReportSource(Protocol):
    """리포트용 이슈 목록: 열린 이슈 전부 + 기간 중 변경된 이슈"""

    def list_for_report(self, since_iso: str) -> list[ReportIssue]: ...


class ReportSummarizer(Protocol):
    """통계를 확인하고 눈여겨볼 점 작성 (LLM). 실패하면 ClassificationFailed"""

    def summarize(self, stats_text: str) -> ReportInsights: ...


class ReportPublisher(Protocol):
    def upsert_report(self, title: str, body: str, marker: str) -> int:
        """marker가 있는 열린 리포트 이슈를 수정하고 없으면 생성. 이슈 번호 반환"""
        ...


class ResultLog(Protocol):
    def append(self, result: PilotResult) -> None: ...
