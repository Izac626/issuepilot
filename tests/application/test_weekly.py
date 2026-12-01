from datetime import UTC, datetime

from issuepilot.application.weekly import WeeklyReport
from issuepilot.domain import report
from issuepilot.domain.models import ReportInsights, ReportIssue

NOW = datetime(2026, 12, 1, tzinfo=UTC)
ONE = [ReportIssue(number=1, title="t", state="open", labels=["bug", "P0"], created_at="2026-11-30T00:00:00+00:00")]


class FakeTracker:
    def __init__(self, issues):
        self.issues, self.since, self.published = issues, None, []

    def list_for_report(self, since_iso):
        self.since = since_iso
        return self.issues

    def upsert_report(self, title, body, marker):
        self.published.append((title, body, marker))
        return 77


class FakeSummarizer:
    def __init__(self, error=None):
        self.error, self.seen = error, None

    def summarize(self, stats_text):
        self.seen = stats_text
        if self.error:
            raise self.error
        return ReportInsights(highlights=["열린 P0이 1건 있습니다"])


def test_publishes_report_with_highlights():
    tracker, summarizer = FakeTracker(ONE), FakeSummarizer()
    out = WeeklyReport(tracker, tracker, summarizer, model="m").run(NOW, days=7)
    assert out.issue_number == 77 and tracker.since.startswith("2026-11-24")
    assert tracker.published[0][2] == report.MARKER and "열린 P0이 1건 있습니다" in out.body
    assert "열린 P0 1건" in summarizer.seen


def test_summarizer_failure_still_publishes_numbers_and_dry_run_writes_nothing():
    tracker = FakeTracker(ONE)
    out = WeeklyReport(tracker, tracker, FakeSummarizer(error=RuntimeError("x"))).run(NOW)
    assert "눈여겨볼 점" not in out.body and "**1건**" in out.body and len(tracker.published) == 1
    dry = WeeklyReport(tracker, tracker).run(NOW, dry_run=True)
    assert dry.issue_number is None and len(tracker.published) == 1


def test_empty_repo_skips_the_model():
    tracker, summarizer = FakeTracker([]), FakeSummarizer()
    WeeklyReport(tracker, tracker, summarizer).run(NOW)
    assert summarizer.seen is None
