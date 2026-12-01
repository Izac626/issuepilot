"""IssueTracker 포트의 GitHub 구현."""
from __future__ import annotations

import os
import subprocess
from datetime import UTC, datetime, timedelta
from itertools import islice

from github import Auth, Github
from github.Repository import Repository

from ...domain.limits import is_trusted
from ...domain.models import ExistingIssue, IssueInput, RepoContext, ReportIssue

EXPAND_DIRS = {"src", "app", "apps", "packages", "lib"}   # 한 단계 더 펼칠 폴더
SKIP_DIRS = {"tests", "test", "node_modules"}
MAX_EXISTING_BODY_CHARS = 2000
MAX_SCANNED_ISSUES = 300   # PR이 섞여 나오므로 limit보다 넉넉히 훑되 상한을 둔다
MAX_COUNTED = 200   # 한도 집계에서 훑는 최대 건수
MAX_REPORT_ISSUES = 1000
REPORT_MARKER_PREFIX = "<!-- issue-pilot-weekly"   # 리포트 이슈는 유사 이슈 후보와 통계에서 뺀다


def is_report_issue(gh_issue) -> bool:
    return (gh_issue.body or "").startswith(REPORT_MARKER_PREFIX)


def is_own_comment(comment, marker: str) -> bool:
    """IssuePilot이 쓴 코멘트인가. 마커는 누구나 적을 수 있으므로 작성자도 확인한다.

    기본 토큰이면 봇 계정, 개인 토큰이면 저장소 구성원이 작성자다. 외부인이 마커를
    흉내 낸 코멘트를 갱신 대상으로 삼지 않는다.
    """
    if not (comment.body or "").startswith(marker):
        return False
    if comment.user.type == "Bot":
        return True
    return is_trusted(comment.raw_data.get("author_association") or "NONE")


def github_token() -> str:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token
    try:  # 로컬 개발: gh CLI 로그인 토큰 사용
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit("GitHub 토큰이 없습니다. GITHUB_TOKEN을 설정하거나 gh auth login을 실행하세요.") from None


def list_dirs(repo: Repository) -> list[str]:
    dirs: list[str] = []
    for item in repo.get_contents(""):
        if item.type != "dir" or item.name.startswith(".") or item.name in SKIP_DIRS:
            continue
        if item.name in EXPAND_DIRS:
            subs = [c.path for c in repo.get_contents(item.path)
                    if c.type == "dir" and not c.name.startswith((".", "_"))]
            dirs.extend(subs or [item.path])
        else:
            dirs.append(item.path)
    return dirs


class GitHubIssueTracker:
    def __init__(self, repo: Repository) -> None:
        self._repo = repo

    @property
    def repo(self) -> Repository:
        return self._repo

    @classmethod
    def connect(cls, repo_name: str) -> GitHubIssueTracker:
        return cls(Github(auth=Auth.Token(github_token())).get_repo(repo_name))

    def fetch(self, issue_number: int) -> tuple[IssueInput, RepoContext]:
        gh_issue = self._repo.get_issue(issue_number)
        issue = IssueInput(
            number=gh_issue.number,
            title=gh_issue.title,
            body=gh_issue.body or "",
            author=gh_issue.user.login,
            created_at=gh_issue.created_at.isoformat(),
            author_association=gh_issue.raw_data.get("author_association") or "NONE",
        )
        ctx = RepoContext(
            repo=self._repo.full_name,
            available_labels=[l.name for l in self._repo.get_labels()],
            top_level_dirs=list_dirs(self._repo),
        )
        return issue, ctx

    def list_existing(self, exclude_number: int, limit: int) -> list[ExistingIssue]:
        """IssueCatalog 포트. 최근 이슈부터, PR과 대상 이슈는 뺀다."""
        found: list[ExistingIssue] = []
        recent = self._repo.get_issues(state="all", sort="created", direction="desc")
        for gh_issue in islice(recent, MAX_SCANNED_ISSUES):
            if gh_issue.pull_request is not None or gh_issue.number == exclude_number or is_report_issue(gh_issue):
                continue
            found.append(ExistingIssue(
                number=gh_issue.number, title=gh_issue.title,
                body=(gh_issue.body or "")[:MAX_EXISTING_BODY_CHARS],
                state="closed" if gh_issue.state == "closed" else "open",
                labels=[l.name for l in gh_issue.labels]))
            if len(found) >= limit:
                break
        return found

    def runs_in_last_hour(self, marker: str) -> int:
        """UsageMeter 포트. 최근 1시간에 새로 달린 분석 코멘트 수 (저장소 전체)."""
        since = datetime.now(UTC) - timedelta(hours=1)
        recent = self._repo.get_issues_comments(sort="created", direction="desc", since=since)
        return sum(1 for c in islice(recent, MAX_COUNTED)
                   if c.created_at >= since and is_own_comment(c, marker))

    def issues_by_author_in_last_day(self, author: str, exclude_number: int) -> int:
        """UsageMeter 포트. 작성자가 최근 24시간에 올린 이슈 수 (지금 처리하는 이슈 제외)."""
        since = datetime.now(UTC) - timedelta(days=1)
        recent = self._repo.get_issues(state="all", creator=author, since=since, sort="created", direction="desc")
        return sum(1 for i in islice(recent, MAX_COUNTED)
                   if i.pull_request is None and i.number != exclude_number and i.created_at >= since)

    def list_for_report(self, since_iso: str) -> list[ReportIssue]:
        """ReportSource 포트. 열린 이슈 전부와 since 이후 변동이 있던 이슈. PR과 리포트 이슈는 뺀다."""
        since = datetime.fromisoformat(since_iso)
        found: dict[int, ReportIssue] = {}
        for listing in (self._repo.get_issues(state="open"), self._repo.get_issues(state="all", since=since)):
            for gh_issue in islice(listing, MAX_REPORT_ISSUES):
                if gh_issue.pull_request is not None or is_report_issue(gh_issue):
                    continue
                found[gh_issue.number] = ReportIssue(
                    number=gh_issue.number, title=gh_issue.title,
                    state="closed" if gh_issue.state == "closed" else "open",
                    labels=[l.name for l in gh_issue.labels], assignees=[a.login for a in gh_issue.assignees],
                    created_at=gh_issue.created_at.isoformat(),
                    closed_at=gh_issue.closed_at.isoformat() if gh_issue.closed_at else None)
        return list(found.values())

    def upsert_report(self, title: str, body: str, marker: str) -> int:
        """ReportPublisher 포트. 열린 리포트 이슈가 있으면 내용을 바꾸고, 없으면 새로 만든다."""
        for gh_issue in islice(self._repo.get_issues(state="open", sort="created", direction="desc"), MAX_COUNTED):
            own = gh_issue.user.type == "Bot" or is_trusted(gh_issue.raw_data.get("author_association") or "NONE")
            if gh_issue.pull_request is None and (gh_issue.body or "").startswith(marker) and own:
                gh_issue.edit(title=title, body=body)
                return gh_issue.number
        return self._repo.create_issue(title=title, body=body).number

    def add_labels(self, issue_number: int, labels: list[str]) -> None:
        self._repo.get_issue(issue_number).add_to_labels(*labels)

    def upsert_comment(self, issue_number: int, body: str, marker: str) -> None:
        gh_issue = self._repo.get_issue(issue_number)
        existing = next((c for c in gh_issue.get_comments() if is_own_comment(c, marker)), None)
        if existing:
            existing.edit(body)
        else:
            gh_issue.create_comment(body)
