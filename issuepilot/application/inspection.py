"""코드 확인: 버그 이슈가 가리키는 폴더의 파일 몇 개를 읽고 의심 위치를 찾는다.

흐름은 고정이다. 파일 목록 → LLM이 파일 선택 → 읽기 → LLM이 위치 지목 → 검증.
LLM 호출은 두 번이고, 읽는 양은 domain.inspection의 상한으로 묶여 있다.
"""
from __future__ import annotations

from ..domain import inspection
from ..domain.models import CodeInspectionResult, IssueInput
from .ports import CodeAnalyst, CodeReader


class TwoStepCodeInspector:
    """CodeInspector 포트의 구현. CodeReader, CodeAnalyst 포트에만 의존한다."""

    def __init__(self, reader: CodeReader, analyst: CodeAnalyst) -> None:
        self._reader = reader
        self._analyst = analyst

    def inspect(self, issue: IssueInput, affected_paths: list[str]) -> CodeInspectionResult | None:
        candidates = inspection.candidate_paths(self._reader.list_files(), affected_paths)
        if not candidates:
            return None
        selection, used_select = self._analyst.select_files(issue, candidates)
        chosen = inspection.pick(selection.paths, candidates)
        tokens_in, tokens_out = used_select.input_tokens, used_select.output_tokens
        if not chosen:
            return CodeInspectionResult(input_tokens=tokens_in, output_tokens=tokens_out)
        files = [inspection.number_lines(p, self._reader.read(p)) for p in chosen]
        raw, used_locate = self._analyst.locate(issue, files)
        findings = [f.model_copy(update={"url": self._reader.permalink(f.path, f.line)})
                    for f in inspection.validate(raw, files)]
        return CodeInspectionResult(
            findings=findings, files_read=chosen,
            input_tokens=tokens_in + used_locate.input_tokens,
            output_tokens=tokens_out + used_locate.output_tokens)
