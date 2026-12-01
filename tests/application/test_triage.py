"""유스케이스를 가짜 어댑터로 검증한다. 네트워크·API 호출 없음."""
from issuepilot.application.triage import TriageIssue
from issuepilot.domain.comment import MARKER
from issuepilot.domain.errors import ClassificationFailed
from issuepilot.domain.models import (
    AssigneeCandidate,
    AssigneeRecommendation,
    ClassifierUsage,
    SimilarIssue,
)


class FakeTracker:
    def __init__(self, issue, ctx):
        self.issue, self.ctx = issue, ctx
        self.labels, self.comments = [], []

    def fetch(self, issue_number):
        return self.issue, self.ctx

    def add_labels(self, issue_number, labels):
        self.labels += labels

    def upsert_comment(self, issue_number, body, marker):
        self.comments.append((body, marker))


class FakeClassifier:
    def __init__(self, raw=None, error=None):
        self.raw, self.error, self.seen_similar = raw, error, None

    def classify(self, issue, ctx, similar):
        self.seen_similar = similar
        if self.error:
            raise self.error
        return self.raw, ClassifierUsage(model="fake", input_tokens=10, output_tokens=5, latency_ms=1)


class FakeLog:
    def __init__(self):
        self.rows = []

    def append(self, result):
        self.rows.append(result)


def test_publishes_labels_and_comment(issue, ctx, raw):
    tracker, log = FakeTracker(issue, ctx), FakeLog()
    outcome = TriageIssue(tracker, FakeClassifier(raw(labels=["backend", "auth"])), result_log=log).run(7)
    assert outcome.ok
    assert tracker.labels == ["bug", "backend", "auth", "P1"]
    assert len(tracker.comments) == 1 and tracker.comments[0][1] == MARKER
    assert len(log.rows) == 1 and log.rows[0].model == "fake"


def test_untrusted_classifier_output_is_filtered(issue, ctx, raw):
    tracker = FakeTracker(issue, ctx)
    TriageIssue(tracker, FakeClassifier(raw(labels=["admin", "wontfix", "backend"]))).run(7)
    assert tracker.labels == ["bug", "backend", "P1"]


def test_dry_run_writes_nothing_to_tracker(issue, ctx, raw):
    tracker = FakeTracker(issue, ctx)
    outcome = TriageIssue(tracker, FakeClassifier(raw())).run(7, dry_run=True)
    assert outcome.ok and outcome.comment and tracker.labels == [] and tracker.comments == []


def test_failure_posts_failure_comment_without_labels(issue, ctx):
    tracker, log = FakeTracker(issue, ctx), FakeLog()
    outcome = TriageIssue(tracker, FakeClassifier(error=ClassificationFailed("본문 내용이 섞인 메시지")),
                          result_log=log).run(7)
    assert not outcome.ok and tracker.labels == [] and log.rows == []
    body = tracker.comments[0][0]
    assert "실패" in body and "본문 내용" not in body      # 예외 메시지는 코멘트에 노출하지 않는다


def test_optional_ports_are_used_when_present(issue, ctx, raw):
    sim = [SimilarIssue(number=3, title="비슷한 이슈", similarity=0.93, state="open")]

    class Finder:
        def find_similar(self, issue):
            return sim

    class Recommender:
        def recommend(self, affected_paths):
            assert affected_paths == ["src/auth"]
            return AssigneeRecommendation(
                candidates=[AssigneeCandidate(login="kim-dev", commits_in_area=7, open_issues=1, score=0.9)],
                reason="커밋 최다")

    tracker = FakeTracker(issue, ctx)
    classifier = FakeClassifier(raw(duplicates=[{"number": 3, "is_duplicate": True, "reason": "같은 증상"}]))
    outcome = TriageIssue(tracker, classifier, finder=Finder(), recommender=Recommender()).run(7)
    assert classifier.seen_similar == sim
    assert "#3" in outcome.comment and "kim-dev" in outcome.comment


class Boom:
    def find_similar(self, issue):
        raise RuntimeError("model download failed")

    def recommend(self, affected_paths):
        raise RuntimeError("api down")


def test_finder_or_recommender_failure_does_not_block_classification(issue, ctx, raw):
    tracker = FakeTracker(issue, ctx)
    outcome = TriageIssue(tracker, FakeClassifier(raw()), finder=Boom(), recommender=Boom()).run(7)
    assert outcome.ok and outcome.result.similar == [] and outcome.result.assignee is None
    assert len(tracker.comments) == 1 and "bug" in tracker.labels


def test_result_keeps_similar_candidates_and_comment_shows_similarity(issue, ctx, raw):
    class Finder:
        def find_similar(self, issue):
            return [SimilarIssue(number=3, title="t", similarity=0.72, state="open")]

    dup = raw(duplicates=[{"number": 3, "is_duplicate": True, "reason": "같은 원인"},
                          {"number": 99, "is_duplicate": True, "reason": "지어낸 번호"}])
    outcome = TriageIssue(FakeTracker(issue, ctx), FakeClassifier(dup), finder=Finder()).run(7, dry_run=True)
    assert [s.number for s in outcome.result.similar] == [3]
    assert "#3 (유사도 0.72)" in outcome.comment and "#99" not in outcome.comment


class FakeInspector:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def inspect(self, issue, affected_paths):
        self.calls.append(affected_paths)
        if self.error:
            raise self.error
        return self.result


def finding_result():
    from issuepilot.domain.models import CodeFinding, CodeInspectionResult
    return CodeInspectionResult(findings=[CodeFinding(
        path="src/auth/login.py", line=12, note="비교 조건이 @x 반대입니다", url="https://example.test/f#L12")])


def test_bug_issue_gets_suspect_locations(issue, ctx, raw):
    tracker, inspector = FakeTracker(issue, ctx), FakeInspector(finding_result())
    TriageIssue(tracker, FakeClassifier(raw()), inspector=inspector).run(7)
    body = tracker.comments[0][0]
    assert inspector.calls == [["src/auth"]]
    assert "**의심 위치**" in body and "[`src/auth/login.py` 12행](https://example.test/f#L12)" in body
    assert "@x" not in body


def test_code_is_not_read_for_non_bugs_or_without_paths(issue, ctx, raw):
    inspector = FakeInspector(finding_result())
    TriageIssue(FakeTracker(issue, ctx), FakeClassifier(raw(type="feature")), inspector=inspector).run(7)
    TriageIssue(FakeTracker(issue, ctx), FakeClassifier(raw(affected_paths=[])), inspector=inspector).run(7)
    assert inspector.calls == []


def test_inspection_failure_does_not_block_publishing(issue, ctx, raw):
    tracker = FakeTracker(issue, ctx)
    outcome = TriageIssue(tracker, FakeClassifier(raw()), inspector=FakeInspector(error=RuntimeError("x"))).run(7)
    assert outcome.ok and tracker.labels and "의심 위치" not in tracker.comments[0][0]


class FakeMeter:
    def __init__(self, runs=0, by_author=0, error=None):
        self.runs, self.by_author, self.error = runs, by_author, error

    def runs_in_last_hour(self, marker):
        if self.error:
            raise self.error
        return self.runs

    def issues_by_author_in_last_day(self, author, exclude_number):
        return self.by_author


def test_over_limit_skips_without_calling_model_or_commenting(issue, ctx, raw):
    from issuepilot.domain.limits import RunLimits
    tracker, classifier = FakeTracker(issue, ctx), FakeClassifier(raw())
    outcome = TriageIssue(tracker, classifier, meter=FakeMeter(runs=5), limits=RunLimits(5, 10)).run(7)
    assert outcome.skipped and classifier.seen_similar is None
    assert tracker.labels == [] and tracker.comments == []


def test_outsider_flood_is_skipped_but_members_are_not(issue, ctx, raw):
    from issuepilot.domain.limits import RunLimits
    meter, limits = FakeMeter(by_author=10), RunLimits(30, 10)
    assert TriageIssue(FakeTracker(issue, ctx), FakeClassifier(raw()), meter=meter, limits=limits).run(7).skipped
    member = issue.model_copy(update={"author_association": "MEMBER"})
    assert not TriageIssue(FakeTracker(member, ctx), FakeClassifier(raw()), meter=meter, limits=limits).run(7).skipped


def test_meter_failure_and_dry_run_do_not_block(issue, ctx, raw):
    from issuepilot.domain.limits import RunLimits
    broken = FakeMeter(error=RuntimeError("x"))
    assert TriageIssue(FakeTracker(issue, ctx), FakeClassifier(raw()), meter=broken, limits=RunLimits()).run(7).labels
    full = FakeMeter(runs=999)
    outcome = TriageIssue(FakeTracker(issue, ctx), FakeClassifier(raw()), meter=full, limits=RunLimits()).run(
        7, dry_run=True)
    assert not outcome.skipped and outcome.comment


def test_outsider_p0_is_not_labelled_automatically(issue, ctx, raw):
    ctx.available_labels.append("needs-triage")
    tracker = FakeTracker(issue, ctx)      # 기본 author_association은 NONE
    TriageIssue(tracker, FakeClassifier(raw(priority="P0"))).run(7)
    assert "P0" not in tracker.labels and "needs-triage" in tracker.labels
    assert "확인 필요" in tracker.comments[0][0]
    owner = issue.model_copy(update={"author_association": "OWNER"})
    tracker = FakeTracker(owner, ctx)
    TriageIssue(tracker, FakeClassifier(raw(priority="P0"))).run(7)
    assert "P0" in tracker.labels and "needs-triage" not in tracker.labels
