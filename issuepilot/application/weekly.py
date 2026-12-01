"""유스케이스: 최근 며칠의 이슈 현황을 집계해 리포트 이슈 하나로 게시한다."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..domain import report
from .ports import ReportPublisher, ReportSource, ReportSummarizer

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReportOutcome:
    title: str
    body: str
    issue_number: int | None = None


class WeeklyReport:
    def __init__(self, source: ReportSource, publisher: ReportPublisher,
                 summarizer: ReportSummarizer | None = None, model: str = "") -> None:
        self._source = source
        self._publisher = publisher
        self._summarizer = summarizer
        self._model = model

    def run(self, now: datetime, days: int = 7, dry_run: bool = False) -> ReportOutcome:
        start = now - timedelta(days=days)
        stats = report.compute(self._source.list_for_report(start.isoformat()), start, now)
        highlights: list[str] = []
        if self._summarizer and (stats.opened or stats.open_total):
            try:   # 관찰 문장은 부가 정보다. 실패해도 숫자는 게시한다
                highlights = self._summarizer.summarize(report.describe(stats)).highlights
            except Exception as e:  # noqa: BLE001
                log.warning("리포트 요약 실패, 통계만 게시: %s", type(e).__name__)
        title = report.title(stats)
        body = report.render(stats, highlights, self._model if highlights else "")
        number = None if dry_run else self._publisher.upsert_report(title, body, report.MARKER)
        return ReportOutcome(title=title, body=body, issue_number=number)
