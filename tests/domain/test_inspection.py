import pytest

from issuepilot.domain import inspection
from issuepilot.domain.models import RawCodeFinding, RawInspection


@pytest.mark.parametrize("path,ok", [
    ("src/api/items.py", True), ("web/app.js", True), ("src/auth/password_reset.py", True),
    ("src/.env", False), ("src/.env.local", False), ("config/secrets.py", False), ("deploy/server.pem", False),
    ("src/credentials.ts", False), ("node_modules/x/index.js", False), ("web/dist/app.js", False),
    ("web/app.min.js", False), ("docs/guide.md", False), ("data/dump.csv", False), ("Makefile", False),
    ("src/.cache/x.py", False),
])
def test_only_source_files_outside_sensitive_names_are_readable(path, ok):
    assert inspection.is_readable(path) is ok


def test_candidates_follow_affected_dir_order_and_stay_inside():
    paths = ["web/app.js", "src/api/items.py", "src/api/.env", "src/apix/other.py", "src/auth/login.py"]
    assert inspection.candidate_paths(paths, ["src/api", "web"]) == ["src/api/items.py", "web/app.js"]


def test_candidates_are_capped():
    paths = [f"src/api/f{i:04}.py" for i in range(500)]
    assert len(inspection.candidate_paths(paths, ["src/api"])) == inspection.MAX_LISTED_PATHS


def test_pick_drops_paths_the_model_invented():
    candidates = [f"src/api/f{i}.py" for i in range(10)]
    picked = inspection.pick(["../../etc/passwd", "src/api/f3.py", "src/api/f3.py", ".env", *candidates], candidates)
    assert picked[0] == "src/api/f3.py" and len(picked) == inspection.MAX_FILES
    assert set(picked) <= set(candidates)


def test_number_lines_clips_and_drops_partial_last_line():
    f = inspection.number_lines("a.py", "x = 1\ny = 2")
    assert f.content == "1| x = 1\n2| y = 2" and f.lines == 2
    long = inspection.number_lines("b.py", ("z" * 99 + "\n") * 100)
    assert long.lines == inspection.MAX_FILE_CHARS // 100 and len(long.content) < inspection.MAX_FILE_CHARS + 600


def test_validate_keeps_only_locations_that_exist():
    files = [inspection.number_lines("a.py", "1\n2\n3")]
    raw = RawInspection(findings=[
        RawCodeFinding(path="a.py", line=2, note="맞음"), RawCodeFinding(path="a.py", line=2, note="중복"),
        RawCodeFinding(path="a.py", line=4, note="범위 밖"), RawCodeFinding(path="a.py", line=0, note="범위 밖"),
        RawCodeFinding(path="b.py", line=1, note="읽지 않은 파일"),
        RawCodeFinding(path="a.py", line=1, note="x"), RawCodeFinding(path="a.py", line=3, note="y"),
    ])
    out = inspection.validate(RawInspection(findings=raw.findings[:5]), files)
    assert [(f.path, f.line, f.note) for f in out] == [("a.py", 2, "맞음")]
    assert len(inspection.validate(RawInspection(findings=raw.findings * 2), files)) == inspection.MAX_FINDINGS
