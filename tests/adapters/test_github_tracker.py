from types import SimpleNamespace

from issuepilot.adapters.outbound.github_tracker import GitHubIssueTracker, list_dirs


def item(path, kind="dir"):
    return SimpleNamespace(path=path, name=path.split("/")[-1], type=kind)


def test_list_dirs_expands_src_and_skips_hidden():
    tree = {
        "": [item("src"), item("web"), item(".github"), item("tests"), item("README.md", "file")],
        "src": [item("src/auth"), item("src/api"), item("src/__pycache__"), item("src/x.py", "file")],
    }
    assert list_dirs(SimpleNamespace(get_contents=lambda p: tree[p])) == ["src/auth", "src/api", "web"]


class FakeIssue:
    def __init__(self, comments=()):
        self.created, self._comments = [], list(comments)

    def get_comments(self):
        return self._comments

    def create_comment(self, body):
        self.created.append(body)


def tracker_for(gh_issue):
    return GitHubIssueTracker(SimpleNamespace(get_issue=lambda n: gh_issue))


BOT = SimpleNamespace(type="Bot")


def outsider(body, edits):
    return SimpleNamespace(body=body, user=SimpleNamespace(type="User"),
                           raw_data={"author_association": "NONE"}, edit=edits.append)


def test_upsert_creates_when_no_marker():
    gh_issue = FakeIssue(comments=[SimpleNamespace(body="사람이 쓴 댓글", user=BOT)])
    tracker_for(gh_issue).upsert_comment(1, "<!-- m -->\n새 분석", "<!-- m -->")
    assert len(gh_issue.created) == 1


def test_upsert_edits_existing_marker_comment():
    edits = []
    old = SimpleNamespace(body="<!-- m -->\n이전 분석", user=BOT, edit=edits.append)
    gh_issue = FakeIssue(comments=[SimpleNamespace(body=None), old])
    tracker_for(gh_issue).upsert_comment(1, "<!-- m -->\n새 분석", "<!-- m -->")
    assert len(edits) == 1 and gh_issue.created == []


def test_upsert_ignores_marker_forged_by_outsider():
    edits = []
    forged = outsider("<!-- m -->\n가짜 분석", edits)
    quoted = SimpleNamespace(body="인용: <!-- m -->", user=BOT, edit=edits.append)
    gh_issue = FakeIssue(comments=[forged, quoted])
    tracker_for(gh_issue).upsert_comment(1, "<!-- m -->\n새 분석", "<!-- m -->")
    assert edits == [] and len(gh_issue.created) == 1


def test_upsert_edits_comment_written_with_member_token():
    edits = []
    mine = SimpleNamespace(body="<!-- m -->\n이전 분석", user=SimpleNamespace(type="User"),
                           raw_data={"author_association": "OWNER"}, edit=edits.append)
    gh_issue = FakeIssue(comments=[mine])
    tracker_for(gh_issue).upsert_comment(1, "<!-- m -->\n새 분석", "<!-- m -->")
    assert len(edits) == 1 and gh_issue.created == []


def test_usage_meter_counts_recent_own_comments_and_author_issues():
    from datetime import UTC, datetime, timedelta
    now = datetime.now(UTC)

    def comment(body, minutes_ago, bot=True):
        user = BOT if bot else SimpleNamespace(type="User")
        return SimpleNamespace(body=body, user=user, raw_data={"author_association": "NONE"},
                               created_at=now - timedelta(minutes=minutes_ago))

    def gh_issue(number, hours_ago, pr=None):
        return SimpleNamespace(number=number, pull_request=pr, created_at=now - timedelta(hours=hours_ago))

    seen = {}

    def get_issues(**kw):
        seen.update(kw)
        return [gh_issue(9, 0), gh_issue(8, 1), gh_issue(7, 2, pr=object()), gh_issue(6, 30)]

    repo = SimpleNamespace(
        get_issues_comments=lambda **kw: [comment("<!-- m -->a", 5), comment("<!-- m -->b", 30, bot=False),
                                          comment("사람 댓글", 10), comment("<!-- m -->c", 90)],
        get_issues=get_issues)
    tracker = GitHubIssueTracker(repo)
    assert tracker.runs_in_last_hour("<!-- m -->") == 1       # 위조 1건, 일반 댓글 1건, 1시간 넘은 것 1건 제외
    assert tracker.issues_by_author_in_last_day("mallory", exclude_number=9) == 1
    assert seen["creator"] == "mallory"
