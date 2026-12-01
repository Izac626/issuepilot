"""외부 입력, LLM 출력 정화

이슈 제목과 본문은 누구나 작성 가능하고 LLM이 작성한 문장도 그 영향을 받음
프롬프트에 넣을 때와 코멘트로 내보낼 때 모두 여기를 거침
"""
from __future__ import annotations

import re
import unicodedata

_TAG_NAMES = r"(new_issue|similar_issues|repo_context|file_list|file)"
# 공백을 끼우거나 전각 꺾쇠를 사용한 변형도 처리
_PROMPT_TAGS = re.compile(rf"[<＜]\s*/?\s*{_TAG_NAMES}\b[^>＞\n]{{0,200}}[>＞]", re.IGNORECASE)
_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)   # 닫히지 않은 주석은 끝까지 제거
_HTML = re.compile(r"<!--.*?(?:-->|\Z)|<[^>]{0,500}>", re.DOTALL)
_URL = re.compile(r"(?:[a-z][a-z0-9+.\-]{1,15}://|www\.)\S+", re.IGNORECASE)
_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_WS = re.compile(r"\s+")
_ISSUE_REF = re.compile(r"#(?=\d)")
ZWSP = "\u200b"


def clip(text: str, limit: int) -> tuple[str, bool]:
    """limit 글자에서 자르기. (결과, 잘렸는지) 반환"""
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def strip_invisible(text: str) -> str:
    """화면에 안 보이는 문자 제거 (제어 문자, 폭 없는 문자, 방향 전환, 유니코드 태그)

    안 보이는 글자로 지시를 숨기거나 글자 순서를 뒤집는 것 방지
    """
    return "".join(ch for ch in text
                   if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf", "Co", "Cs"))


def for_prompt(text: str) -> str:
    """프롬프트에 넣을 이슈 텍스트

    - 구획 태그를 흉내 낸 문자열 무력화
    - HTML 주석, 안 보이는 문자 제거. 사람이 화면에서 확인하는 내용만 모델에 전달하기 위함
    """
    text = _HTML_COMMENT.sub("", strip_invisible(text))
    return _PROMPT_TAGS.sub("[tag]", text)


def for_code_prompt(text: str) -> str:
    """프롬프트에 넣을 소스 코드. 주석은 코드라서 유지하고 태그 위조와 안 보이는 문자만 처리"""
    return _PROMPT_TAGS.sub("[tag]", strip_invisible(text))


def for_comment(text: str, limit: int = 200) -> str:
    """LLM이 작성한 문장을 코멘트에 넣기 전에 정화

    - 줄바꿈, 표 구분자 제거 (표나 마크다운이 깨지는 것 방지)
    - HTML, 링크, URL 제거. 남은 꺾쇠와 &는 엔티티로 변환 (피싱 링크, 숨은 마커 방지)
    - @멘션, #이슈 참조 무력화 (누구나 호출하거나 다른 저장소에 역참조 남기는 것 방지)
    - 안 보이는 문자 제거
    """
    text = _WS.sub(" ", strip_invisible(text))   # 줄바꿈이 낀 태그도 한 줄로 만든 뒤 제거
    text = _MD_LINK.sub(r"\1", text)
    text = _HTML.sub("", text)
    text = _URL.sub("[링크 생략]", text)
    text = text.replace("|", "/").replace("`", "'")
    text = _WS.sub(" ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace("@", "@" + ZWSP)
    return _ISSUE_REF.sub("#" + ZWSP, text)
