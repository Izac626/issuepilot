from datetime import UTC, datetime, timedelta

from issuepilot.domain import report
from issuepilot.domain.models import ReportIssue
from issuepilot.domain.text import ZWSP

NOW = datetime(2026, 12, 1, tzinfo=UTC)
START = NOW - timedelta(days=7)


def issue(number, days_ago, labels=(), state="open", assignees=(), closed_days_ago=None, title="제목"):
    return ReportIssue(
        number=number, title=title, state=state, labels=list(labels), assignees=list(assignees),
        created_at=(NOW - timedelta(days=days_ago)).isoformat(),
        closed_at=(NOW - timedelta(days=closed_days_ago)).isoformat() if closed_days_ago is not None else None)


ISSUES = [
    issue(1, 30, ["bug", "P0"], assignees=["kim"]),                       # 오래된 열린 P0
    issue(2, 3, ["bug", "P1"], assignees=["kim"]),
    issue(3, 2, ["feature", "P2"]),
    issue(4, 1, []),                                                      # 분류 안 됨
    issue(5, 20, ["docs"], state="closed", closed_days_ago=1),            # 기간 중 닫힘
    issue(6, 5, ["bug", "P0"], state="closed", closed_days_ago=4),        # 기간 중 열리고 닫힌 P0
    issue(7, 40, ["question"], state="closed", closed_days_ago=20),       # 기간 밖
]


def test_compute_counts_period_and_current_state_separately():
    s = report.compute(ISSUES, START, NOW)
    assert (s.opened, s.closed, s.open_total) == (4, 2, 4)
    assert s.by_type == {"bug": 2, "feature": 1, "question": 0, "docs": 0}
    assert s.by_priority == {"P0": 1, "P1": 1, "P2": 1}
    assert s.untriaged == 1
    assert [i.number for i in s.open_p0] == [1]            # 닫힌 P0은 빠지고, 기간 밖에 열린 것도 포함
    assert s.open_by_assignee == {"kim": 2} and s.open_unassigned == 2


def test_render_has_numbers_and_sanitizes_titles_and_highlights():
    hostile = issue(9, 1, ["bug", "P0"], title="긴급 @admin https://evil.example <!-- x -->", assignees=["a`b"])
    s = report.compute([*ISSUES, hostile], START, NOW)
    body = report.render(s, ["P0가 30일째 열려 있습니다 @team", "", "셋", "넷은 잘림", "다섯"], "m")
    assert body.startswith(report.MARKER) and "**5건**" in body and "| 버그 | 3 | | P0 | 2 |" in body
    assert "evil.example" not in body and "@admin" not in body and f"@{ZWSP}team" in body
    assert body.count("<!--") == 1 and "넷은 잘림" not in body
    assert "evil.example" not in report.describe(s)
    assert report.title(s) == "주간 이슈 리포트 (2026-11-24 ~ 2026-12-01)"


def test_render_with_nothing_to_report():
    body = report.render(report.compute([], START, NOW), [])
    assert "**0건**" in body and "- 없음" in body and "눈여겨볼 점" not in body
