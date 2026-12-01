import pytest

from issuepilot.domain.limits import RunLimits, is_trusted


@pytest.mark.parametrize("assoc,ok", [("OWNER", True), ("MEMBER", True), ("COLLABORATOR", True),
                                      ("CONTRIBUTOR", False), ("FIRST_TIMER", False), ("NONE", False), ("", False)])
def test_only_repo_members_are_trusted(assoc, ok):
    assert is_trusted(assoc) is ok


def test_hourly_limit_applies_to_everyone():
    limits = RunLimits(max_runs_per_hour=3, max_issues_per_author_per_day=0)
    assert limits.exceeded(2, 0, "NONE") is None
    assert "1시간" in limits.exceeded(3, 0, "OWNER")


def test_author_limit_applies_only_to_outsiders():
    limits = RunLimits(max_runs_per_hour=0, max_issues_per_author_per_day=2)
    assert limits.exceeded(999, 1, "NONE") is None
    assert "24시간" in limits.exceeded(0, 2, "CONTRIBUTOR")
    assert limits.exceeded(0, 50, "MEMBER") is None


def test_zero_disables_limits():
    assert RunLimits(0, 0).exceeded(10**6, 10**6, "NONE") is None
