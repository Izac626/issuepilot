"""CodeAnalyst 포트의 Anthropic(Claude) 구현."""
from __future__ import annotations

import time
from pathlib import Path
from typing import TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from ...config import Settings
from ...domain import text
from ...domain.errors import ClassificationFailed
from ...domain.models import ClassifierUsage, CodeFile, FileSelection, IssueInput, RawInspection

PROMPTS = Path(__file__).resolve().parent / "prompts"
SELECT_PROMPT = (PROMPTS / "inspect_select.md").read_text(encoding="utf-8")
LOCATE_PROMPT = (PROMPTS / "inspect_locate.md").read_text(encoding="utf-8")

T = TypeVar("T", bound=BaseModel)


def build_issue_block(issue: IssueInput, settings: Settings) -> str:
    title, _ = text.clip(issue.title, settings.max_title_chars)
    body, truncated = text.clip(issue.body, settings.max_body_chars)
    return (f"<new_issue>\n제목: {text.for_prompt(title)}\n\n본문:\n{text.for_prompt(body) or '(본문 없음)'}"
            f"{' [이하 생략됨]' if truncated else ''}\n</new_issue>")


def build_file_list_block(paths: list[str]) -> str:
    return "<file_list>\n" + "\n".join(text.for_code_prompt(p) for p in paths) + "\n</file_list>"


def build_files_block(files: list[CodeFile]) -> str:
    return "\n\n".join(
        f'<file path="{text.for_code_prompt(f.path)}">\n{text.for_code_prompt(f.content)}\n</file>' for f in files)


class AnthropicCodeAnalyst:
    def __init__(self, settings: Settings, client: anthropic.Anthropic | None = None) -> None:
        self._settings = settings
        self._client = client or anthropic.Anthropic()

    def select_files(self, issue: IssueInput, paths: list[str]) -> tuple[FileSelection, ClassifierUsage]:
        user = (f"{build_file_list_block(paths)}\n\n{build_issue_block(issue, self._settings)}\n\n"
                "읽을 파일을 골라 주세요.")
        return self._ask(SELECT_PROMPT, user, FileSelection)

    def locate(self, issue: IssueInput, files: list[CodeFile]) -> tuple[RawInspection, ClassifierUsage]:
        user = (f"{build_files_block(files)}\n\n{build_issue_block(issue, self._settings)}\n\n"
                "위 코드에서 의심 위치를 찾아 주세요.")
        return self._ask(LOCATE_PROMPT, user, RawInspection)

    def _ask(self, system: str, user: str, schema: type[T]) -> tuple[T, ClassifierUsage]:
        s = self._settings
        tokens_in = tokens_out = 0
        last_error = ""
        start = time.monotonic()
        for attempt in range(s.max_retries + 1):
            try:
                resp = self._client.messages.parse(
                    model=s.model, max_tokens=s.max_output_tokens, system=system,
                    messages=[{"role": "user", "content": user}],
                    output_config={"effort": s.effort}, output_format=schema)
            except ValidationError as e:
                last_error = f"schema validation ({e.error_count()} errors)"
                continue
            except anthropic.APIError as e:
                raise ClassificationFailed(type(e).__name__) from e
            usage = resp.usage
            tokens_in += usage.input_tokens + (usage.cache_read_input_tokens or 0) \
                + (usage.cache_creation_input_tokens or 0)
            tokens_out += usage.output_tokens
            if resp.stop_reason == "refusal":
                raise ClassificationFailed("model refused the request")
            if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
                last_error = f"stop_reason={resp.stop_reason}"
                continue
            return resp.parsed_output, ClassifierUsage(
                model=s.model, input_tokens=tokens_in, output_tokens=tokens_out,
                latency_ms=int((time.monotonic() - start) * 1000), retries=attempt)
        raise ClassificationFailed(f"no valid output after {s.max_retries + 1} attempts: {last_error}")
