"""주간 리포트의 집계와 본문 생성. 외부 입출력 없음.

숫자는 전부 여기서 계산한다. LLM은 이 통계를 읽고 관찰 문장만 쓴다.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from .models import ReportIssue
from .text import for_comment

MARKER = "<!-- issue-pilot-weekly -->"
TYPES = ("bug", "feature", "question", "docs")
PRIORITIES = ("P0", "P1", "P2")
TYPE_KO = {"bug": "버그", "feature": "기능 요청", "question": "질문", "docs": "문서"}
MAX_LISTED = 10
MAX_HIGHLIGHTS = 3


@dataclass(frozen=True)
class WeeklyStats:
    start: datetime
    end: datetime
    opened: int = 0
    closed: int = 0
    open_total: int = 0
    by_type: dict[str, int] = field(default_factory=dict)          # 기간 중 새로 열린 이슈
    by_priority: dict[str, int] = field(default_factory=dict)      # 기간 중 새로 열린 이슈
    untriaged: int = 0                                             # 새로 열렸는데 유형 라벨이 없는 이슈
    open_p0: list[ReportIssue] = field(default_factory=list)       # 지금 열려 있는 P0 전체
    open_by_assignee: dict[str, int] = field(default_factory=dict)
    open_unassigned: int = 0


def compute(issues: list[ReportIssue], start: datetime, end: datetime) -> WeeklyStats:
    def within(stamp: str | None) -> bool:
        return stamp is not None and start <= datetime.fromisoformat(stamp) < end

    new = [i for i in issues if within(i.created_at)]
    still_open = [i for i in issues if i.state == "open"]
    load: Counter[str] = Counter()
    for i in still_open:
        load.update(i.assignees)
    return WeeklyStats(
        start=start, end=end, opened=len(new), closed=sum(within(i.closed_at) for i in issues),
        open_total=len(still_open),
        by_type={t: sum(t in i.labels for i in new) for t in TYPES},
        by_priority={p: sum(p in i.labels for i in new) for p in PRIORITIES},
        untriaged=sum(not set(i.labels) & set(TYPES) for i in new),
        open_p0=sorted((i for i in still_open if "P0" in i.labels), key=lambda i: i.created_at),
        open_by_assignee=dict(load.most_common()),
        open_unassigned=sum(not i.assignees for i in still_open),
    )


def describe(stats: WeeklyStats) -> str:
    """요약기에 넘길 통계 텍스트. 이슈 제목은 외부 사용자가 쓴 글이라 정화해서 넣는다."""
    lines = [
        f"기간: {stats.start:%Y-%m-%d} ~ {stats.end:%Y-%m-%d}",
        f"새로 열림 {stats.opened}건, 닫힘 {stats.closed}건, 현재 열린 이슈 {stats.open_total}건",
        "새 이슈 유형: " + ", ".join(f"{t} {n}" for t, n in stats.by_type.items()),
        "새 이슈 우선순위: " + ", ".join(f"{p} {n}" for p, n in stats.by_priority.items()),
        f"분류되지 않은 새 이슈 {stats.untriaged}건, 담당자 없는 열린 이슈 {stats.open_unassigned}건",
        "담당자별 열린 이슈: " + (", ".join(f"{a} {n}" for a, n in stats.open_by_assignee.items()) or "없음"),
        f"열린 P0 {len(stats.open_p0)}건:",
    ]
    lines += [f"- #{i.number} {for_comment(i.title, 80)} (등록 {i.created_at[:10]})"
              for i in stats.open_p0[:MAX_LISTED]]
    return "\n".join(lines)


def title(stats: WeeklyStats) -> str:
    return f"주간 이슈 리포트 ({stats.start:%Y-%m-%d} ~ {stats.end:%Y-%m-%d})"


def render(stats: WeeklyStats, highlights: list[str], model: str = "") -> str:
    lines = [
        MARKER,
        f"### 🤖 IssuePilot 주간 리포트 ({stats.start:%Y-%m-%d} ~ {stats.end:%Y-%m-%d})",
        "",
        f"새로 열린 이슈 **{stats.opened}건**, 닫힌 이슈 **{stats.closed}건**, 현재 열린 이슈 **{stats.open_total}건**",
    ]
    notes = [for_comment(h) for h in highlights[:MAX_HIGHLIGHTS]]
    notes = [n for n in notes if n]
    if notes:
        lines += ["", "**눈여겨볼 점**"] + [f"- {n}" for n in notes]
    lines += ["", "**새 이슈 분포**", "", "| 유형 | 건수 | | 우선순위 | 건수 |", "|---|---|---|---|---|"]
    rows = max(len(TYPES), len(PRIORITIES))
    for k in range(rows):
        left = f"| {TYPE_KO[TYPES[k]]} | {stats.by_type.get(TYPES[k], 0)} |" if k < len(TYPES) else "| | |"
        right = f" | {PRIORITIES[k]} | {stats.by_priority.get(PRIORITIES[k], 0)} |" if k < len(PRIORITIES) else " | | |"
        lines.append(left + right)
    if stats.untriaged:
        lines += ["", f"유형 라벨이 없는 새 이슈가 {stats.untriaged}건 있습니다."]
    lines += ["", f"**처리되지 않은 P0** ({len(stats.open_p0)}건)"]
    lines += [f"- #{i.number} {for_comment(i.title, 80)} (등록 {i.created_at[:10]}, "
              f"담당 {', '.join(for_comment(a, 40) for a in i.assignees) or '없음'})"
              for i in stats.open_p0[:MAX_LISTED]] or ["- 없음"]
    if len(stats.open_p0) > MAX_LISTED:
        lines.append(f"- 외 {len(stats.open_p0) - MAX_LISTED}건")
    lines += ["", "**담당자별 열린 이슈**"]
    lines += [f"- `{for_comment(a, 40)}` {n}건" for a, n in list(stats.open_by_assignee.items())[:MAX_LISTED]]
    lines.append(f"- 담당자 없음 {stats.open_unassigned}건")
    footer = "숫자는 라벨과 담당자 정보에서 계산했습니다."
    if notes:
        footer = "숫자는 라벨과 담당자 정보에서 계산했고, '눈여겨볼 점'만 LLM이 썼습니다."
    lines += ["", f"<sub>{footer}{' · ' + model if model else ''}</sub>"]
    return "\n".join(lines)
