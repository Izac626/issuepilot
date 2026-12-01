"""데이터 모델 (v1.4, 2026-12-01)

pydantic 외의 외부 라이브러리나 다른 계층은 import X
필드는 추가만 가능. 삭제하거나 타입을 바꾸면 SCHEMA_VERSION을 올리고
docs/02_아키텍처_인터페이스.md 변경 이력에 기록
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.4"

IssueType = Literal["bug", "feature", "question", "docs"]
Priority = Literal["P0", "P1", "P2"]
MissingInfo = Literal["repro_steps", "environment", "expected_behavior", "actual_behavior"]


# --- 이슈, 저장소 정보 ---
class IssueInput(BaseModel):
    number: int
    title: str
    body: str = ""
    author: str
    created_at: str  # ISO 8601
    author_association: str = "NONE"   # OWNER, MEMBER, NONE 등 GitHub이 주는 값


class RepoContext(BaseModel):
    repo: str                              # "owner/name"
    available_labels: list[str]            # 저장소에 실제로 있는 라벨
    top_level_dirs: list[str]              # 예: ["src/auth", "src/api", "web", "docs"]
    recent_issue_numbers: list[int] = []   # 현재 사용 X (초기 설계의 임베딩 저장소용)


# --- 유사 이슈 ---
class ExistingIssue(BaseModel):
    """저장소에 이미 있는 이슈. 유사 이슈 검색 대상"""
    number: int
    title: str
    body: str = ""
    state: Literal["open", "closed"] = "open"


class SimilarIssue(BaseModel):
    number: int
    title: str
    similarity: float = Field(ge=0, le=1)
    state: Literal["open", "closed"]
    excerpt: str = ""              # 본문 앞부분. 중복 판정 시 LLM에 같이 전달


# --- 분류 결과 (LLM 출력) ---
class DuplicateJudgement(BaseModel):
    number: int
    is_duplicate: bool
    reason: str


class Classification(BaseModel):
    type: IssueType
    labels: list[str] = Field(max_length=3, description="available_labels 안에서만 선택")
    priority: Priority
    priority_reason: str
    affected_paths: list[str] = Field(max_length=3, description="top_level_dirs 기준 경로")
    summary_ko: str = Field(max_length=100)
    duplicates: list[DuplicateJudgement] = []
    missing_info: list[MissingInfo] = []   # bug일 때만 사용


class RawClassification(BaseModel):
    """LLM이 출력한 원본 결과. 길이, 허용값 검사는 domain.policy에서 진행"""
    type: IssueType
    labels: list[str]
    priority: Priority
    priority_reason: str
    affected_paths: list[str]
    summary_ko: str
    duplicates: list[DuplicateJudgement]
    missing_info: list[MissingInfo]


class ClassifierUsage(BaseModel):
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    retries: int = 0
    truncated: bool = False


# --- 담당자 추천 ---
class AssigneeCandidate(BaseModel):
    login: str
    commits_in_area: int
    open_issues: int
    score: float


class AssigneeRecommendation(BaseModel):
    candidates: list[AssigneeCandidate] = Field(max_length=2)
    reason: str


# --- 코드 확인 (옵션) ---
class CodeFile(BaseModel):
    path: str
    content: str                   # 줄 번호 붙인 본문
    lines: int


class RawCodeFinding(BaseModel):
    path: str
    line: int
    note: str


class FileSelection(BaseModel):
    """LLM이 고른 파일. 실제 목록에 있는지는 domain.inspection에서 확인"""
    paths: list[str]


class RawInspection(BaseModel):
    findings: list[RawCodeFinding]


class CodeFinding(BaseModel):
    path: str
    line: int
    note: str
    url: str = ""                  # 링크는 코드에서 생성. LLM 출력 X


class CodeInspectionResult(BaseModel):
    findings: list[CodeFinding] = []
    files_read: list[str] = []
    input_tokens: int = 0
    output_tokens: int = 0


# --- 주간 리포트 ---
class ReportIssue(BaseModel):
    number: int
    title: str
    state: Literal["open", "closed"]
    labels: list[str] = []
    assignees: list[str] = []
    created_at: str                # ISO 8601
    closed_at: str | None = None


class ReportInsights(BaseModel):
    """LLM이 통계를 확인하고 작성한 문장. 숫자는 코드가 계산한 값만 리포트에 사용"""
    highlights: list[str]


# --- 최종 결과 ---
class PilotResult(BaseModel):
    schema_version: str = SCHEMA_VERSION
    issue: IssueInput
    classification: Classification
    assignee: AssigneeRecommendation | None = None
    similar: list[SimilarIssue] = []
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    retries: int = 0
    truncated: bool = False        # 본문이 길어서 잘렸는지 여부
    inspection: CodeInspectionResult | None = None   # 코드 확인 결과 (버그 이슈만)
    priority_needs_review: bool = False   # 외부인의 P0이라 라벨을 붙이지 않았는지 여부


# --- 평가셋 ---
class GoldRow(BaseModel):
    """eval/eval_set.csv 한 행. 컬럼 설명은 eval/eval_set_README.md"""
    id: int
    title: str
    body: str
    gold_type: IssueType
    gold_labels: list[str]
    gold_priority: Priority
    gold_duplicate_of: int | None = None
    gold_missing_info: list[MissingInfo] = []
    gold_affected_path: str = ""
    source: Literal["manual", "fastapi", "streamlit"] = "manual"
