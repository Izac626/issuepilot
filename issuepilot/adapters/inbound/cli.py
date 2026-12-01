"""인바운드 어댑터: 명령행과 GitHub Actions 환경 변수.

  python -m issuepilot --repo owner/name --issue 12 [--dry-run]
  python -m issuepilot --repo owner/name --weekly-report [--days 7] [--dry-run]
"""
from __future__ import annotations

import argparse
import logging
import os
import re
from datetime import UTC, datetime

from github import GithubException

from ...bootstrap import build_triage, build_weekly_report

log = logging.getLogger("issuepilot")


def parse_issue_number(raw: str | None) -> int | None:
    """환경 변수로 들어온 이슈 번호를 검증한다. ASCII 숫자가 아니면 None."""
    if raw and re.fullmatch(r"[1-9][0-9]{0,8}", raw):
        return int(raw)
    return None


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="issuepilot")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    ap.add_argument("--issue", type=int, default=parse_issue_number(os.environ.get("ISSUE_NUMBER")))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--weekly-report", action="store_true",
                    default=os.environ.get("PILOT_MODE", "triage") == "weekly-report")
    ap.add_argument("--days", type=int, default=7, choices=range(1, 32), metavar="1-31")
    a = ap.parse_args(argv)
    if os.environ.get("PILOT_MODE", "triage") not in {"triage", "weekly-report"}:
        ap.error("PILOT_MODE는 triage 또는 weekly-report여야 합니다")
    if not a.repo or not (a.issue or a.weekly_report):
        ap.error("--repo와 --issue(또는 --weekly-report)가 필요합니다")
    try:
        if a.weekly_report:
            report = build_weekly_report(a.repo).run(datetime.now(UTC), days=a.days, dry_run=a.dry_run)
            print(f"report issue={report.issue_number}\n\n# {report.title}\n\n{report.body}")
            return 0
        outcome = build_triage(a.repo).run(a.issue, dry_run=a.dry_run)
    except GithubException as e:
        log.error("GitHub API 오류: %s %s", e.status, (e.data or {}).get("message", ""))
        return 2
    if outcome.skipped:
        print(f"skipped: {outcome.skipped}")
        return 0
    print(f"labels={outcome.labels}\n\n{outcome.comment}")
    return 0 if outcome.ok else 1
