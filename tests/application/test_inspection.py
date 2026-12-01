from issuepilot.application.inspection import TwoStepCodeInspector
from issuepilot.domain.models import ClassifierUsage, FileSelection, RawCodeFinding, RawInspection

USED = ClassifierUsage(model="fake", input_tokens=100, output_tokens=10)


class FakeReader:
    def __init__(self, files):
        self.files, self.read_paths = files, []

    def list_files(self):
        return list(self.files)

    def read(self, path):
        self.read_paths.append(path)
        return self.files[path]

    def permalink(self, path, line):
        return f"https://example.test/{path}#L{line}"


class FakeAnalyst:
    def __init__(self, selected, findings=()):
        self.selected, self.findings, self.listed, self.located = selected, list(findings), None, None

    def select_files(self, issue, paths):
        self.listed = paths
        return FileSelection(paths=self.selected), USED

    def locate(self, issue, files):
        self.located = files
        return RawInspection(findings=self.findings), USED


FILES = {"src/api/items.py": "def f():\n    return 1\n", "src/api/.env": "KEY=1", "src/auth/login.py": "x = 1"}


def test_reads_only_selected_candidates_and_links_findings(issue):
    reader = FakeReader(FILES)
    analyst = FakeAnalyst(["src/api/items.py", "src/api/.env", "src/auth/login.py"],
                          [RawCodeFinding(path="src/api/items.py", line=2, note="검사 없음"),
                           RawCodeFinding(path="src/api/items.py", line=99, note="없는 줄")])
    out = TwoStepCodeInspector(reader, analyst).inspect(issue, ["src/api"])
    assert analyst.listed == ["src/api/items.py"]             # 민감 파일, 다른 폴더는 목록에 없음
    assert reader.read_paths == ["src/api/items.py"]          # 모델이 선택해도 후보 밖 파일은 읽기 X
    assert [(f.line, f.url) for f in out.findings] == [(2, "https://example.test/src/api/items.py#L2")]
    assert out.input_tokens == 200 and out.files_read == ["src/api/items.py"]


def test_no_candidates_means_no_model_call(issue):
    analyst = FakeAnalyst([])
    assert TwoStepCodeInspector(FakeReader(FILES), analyst).inspect(issue, ["docs"]) is None
    assert analyst.listed is None


def test_empty_selection_skips_reading(issue):
    reader, analyst = FakeReader(FILES), FakeAnalyst([])
    out = TwoStepCodeInspector(reader, analyst).inspect(issue, ["src/api"])
    assert out.findings == [] and reader.read_paths == [] and analyst.located is None
