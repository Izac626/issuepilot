"""ReportSummarizer 포트의 Anthropic(Claude) 구현."""
from __future__ import annotations

import re
from pathlib import Path

import anthropic
from pydantic import ValidationError

from ...config import Settings
from ...domain import text
from ...domain.errors import ClassificationFailed
from ...domain.models import ReportInsights

PROMPT = (Path(__file__).resolve().parent / "prompts" / "weekly.md").read_text(encoding="utf-8")
STATS_TAG = re.compile(r"[<＜]\s*/?\s*stats\b[^>＞\n]{0,200}[>＞]", re.IGNORECASE)


class AnthropicReportSummarizer:
    def __init__(self, settings: Settings, client: anthropic.Anthropic | None = None) -> None:
        self._settings = settings
        self._client = client or anthropic.Anthropic()

    def summarize(self, stats_text: str) -> ReportInsights:
        s = self._settings
        body = STATS_TAG.sub("[tag]", text.for_prompt(stats_text))
        try:
            resp = self._client.messages.parse(
                model=s.model, max_tokens=s.max_output_tokens, system=PROMPT,
                messages=[{"role": "user", "content": f"<stats>\n{body}\n</stats>\n\n관찰을 적어 주세요."}],
                output_config={"effort": s.effort}, output_format=ReportInsights)
        except ValidationError as e:
            raise ClassificationFailed(f"schema validation ({e.error_count()} errors)") from e
        except anthropic.APIError as e:
            raise ClassificationFailed(type(e).__name__) from e
        if resp.stop_reason in {"refusal", "max_tokens"} or resp.parsed_output is None:
            raise ClassificationFailed(f"stop_reason={resp.stop_reason}")
        return resp.parsed_output
