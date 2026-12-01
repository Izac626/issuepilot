"""유스케이스: 이슈 하나를 분석해 라벨과 코멘트를 게시한다."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from ..domain import comment, policy
from ..domain.errors import ClassificationFailed
from ..domain.limits import RunLimits
from ..domain.models import (
    AssigneeRecommendation,
    Classification,
    CodeInspectionResult,
    IssueInput,
    PilotResult,
    SimilarIssue,
)
from .ports import (
    AssigneeRecommender,
    CodeInspector,
    IssueClassifier,
    IssueTracker,
    ResultLog,
    SimilarIssueFinder,
    UsageMeter,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class TriageOutcome:
    ok: bool
    labels: list[str]
    comment: str
    result: PilotResult | None = None
    skipped: str = ""   # 실행 한도로 건너뛴 사유


class TriageIssue:
    def __init__(self, tracker: IssueTracker, classifier: IssueClassifier,
                 finder: SimilarIssueFinder | None = None,
                 recommender: AssigneeRecommender | None = None,
                 result_log: ResultLog | None = None,
                 inspector: CodeInspector | None = None,
                 meter: UsageMeter | None = None, limits: RunLimits | None = None) -> None:
        self._tracker = tracker
        self._classifier = classifier
        self._finder = finder
        self._recommender = recommender
        self._log = result_log
        self._inspector = inspector
        self._meter = meter
        self._limits = limits

    # 중복 탐지, 담당자 추천, 코드 확인은 부가 기능이다. 실패해도 분류는 게시한다.
    def _find_similar(self, issue: IssueInput) -> list[SimilarIssue]:
        if not self._finder:
            return []
        try:
            return self._finder.find_similar(issue)
        except Exception as e:  # noqa: BLE001
            log.warning("유사 이슈 검색 실패, 중복 판정 없이 진행: %s", type(e).__name__)
            return []

    def _recommend(self, affected_paths: list[str]) -> AssigneeRecommendation | None:
        if not self._recommender:
            return None
        try:
            return self._recommender.recommend(affected_paths)
        except Exception as e:  # noqa: BLE001
            log.warning("담당자 추천 실패, 추천 없이 진행: %s", type(e).__name__)
            return None

    def _inspect(self, issue: IssueInput, c: Classification) -> CodeInspectionResult | None:
        """코드 확인은 버그 이슈에만, 영향 폴더가 있을 때만 한다."""
        if not self._inspector or c.type != "bug" or not c.affected_paths:
            return None
        try:
            return self._inspector.inspect(issue, c.affected_paths)
        except Exception as e:  # noqa: BLE001
            log.warning("코드 확인 실패, 의심 위치 없이 진행: %s", type(e).__name__)
            return None

    def _over_limit(self, issue: IssueInput) -> str | None:
        """실행 한도를 넘었으면 사유. 집계에 실패하면 분석을 막지 않고 진행한다."""
        if not self._meter or not self._limits:
            return None
        try:
            return self._limits.exceeded(
                self._meter.runs_in_last_hour(comment.MARKER),
                self._meter.issues_by_author_in_last_day(issue.author, issue.number),
                issue.author_association)
        except Exception as e:  # noqa: BLE001
            log.warning("실행 한도 집계 실패, 한도 확인 없이 진행: %s", type(e).__name__)
            return None

    def run(self, issue_number: int, dry_run: bool = False) -> TriageOutcome:
        issue, ctx = self._tracker.fetch(issue_number)
        if not dry_run and (reason := self._over_limit(issue)):
            # LLM을 부르지 않고 코멘트도 달지 않는다. 한도를 넘긴 쪽에 봇이 반응하지 않게 한다.
            log.warning("이슈 #%d 건너뜀, 실행 한도 초과: %s", issue_number, reason)
            return TriageOutcome(ok=True, labels=[], comment="", skipped=reason)
        similar = self._find_similar(issue)

        try:
            raw, usage = self._classifier.classify(issue, ctx, similar)
        except ClassificationFailed as e:
            log.error("이슈 #%d 분류 실패: %s", issue_number, e)
            body = comment.render_failure(type(e).__name__)
            if not dry_run:
                self._tracker.upsert_comment(issue_number, body, comment.MARKER)
            return TriageOutcome(ok=False, labels=[], comment=body)

        classification = policy.normalize(raw, ctx, similar)
        assignee = self._recommend(classification.affected_paths)
        result = PilotResult(issue=issue, classification=classification, assignee=assignee,
                             similar=similar, inspection=self._inspect(issue, classification),
                             priority_needs_review=policy.needs_priority_review(
                                 classification.priority, issue.author_association),
                             **usage.model_dump())
        labels = policy.labels_to_apply(result, ctx.available_labels)
        body = comment.render_comment(result)

        if not dry_run:
            if labels:
                self._tracker.add_labels(issue_number, labels)
            self._tracker.upsert_comment(issue_number, body, comment.MARKER)
        if self._log:
            self._log.append(result)
        log.info("이슈 #%d %s: tokens=%d/%d latency=%dms retries=%d", issue_number,
                 "dry-run" if dry_run else "published", usage.input_tokens, usage.output_tokens,
                 usage.latency_ms, usage.retries)
        return TriageOutcome(ok=True, labels=labels, comment=body, result=result)
