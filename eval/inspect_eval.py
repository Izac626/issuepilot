"""코드 확인(의심 위치) 측정. 테스트 저장소의 기존 버그 이슈를 게시 없이 다시 분석한다 (비용 발생).

  PILOT_INSPECT_CODE=true python eval/inspect_eval.py

정답은 (파일, 원인 함수의 줄 범위)다. 테스트 저장소 코드가 바뀌면 줄 범위를 갱신해야 한다.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from issuepilot.bootstrap import build_triage  # noqa: E402

REPO = "Izac626/issuepilot-testbed"
# 이슈 번호: (원인 파일, 시작 줄, 끝 줄). None이면 코드로 원인을 짚을 수 없는 이슈 (비워 두는 것이 정답)
GOLD: dict[int, tuple[str, int, int] | None] = {
    31: ("src/api/items.py", 39, 44),          # 없는 item 삭제 시 KeyError
    34: ("src/api/items.py", 29, 36),          # 수정 시 소유자 검사 없음
    3: ("src/auth/password_reset.py", 11, 23),  # 메일을 실제로 보내지 않음
    11: ("src/auth/login.py", 17, 20),         # 가입 시 이메일 중복 검사 없음
    9: ("src/db/migrate.py", 14, 25),          # 적용 여부와 무관하게 SQL 실행
    16: ("src/api/ratelimit.py", 10, 20),      # 한도 초과 예외가 ApiError가 아님
    25: ("src/auth/session.py", 16, 18),       # 쿠키에 Secure 없음
    1: ("web/app.js", 1, 17),                  # 토큰을 메모리에만 보관
    40: ("web/app.js", 23, 29),                # 입력마다 요청
    6: None,                                   # 사이드바 CSS 문제. 읽는 파일에 근거 없음
    14: None,                                  # CI 간헐 실패. 원인 정보 없음
    30: None,                                  # "가끔 안 됩니다". 정보 부족
}


def run(number: int) -> dict:
    outcome = build_triage(REPO).run(number, dry_run=True)
    r = outcome.result
    ins = r.inspection if r else None
    found = [(f.path, f.line, f.note) for f in ins.findings] if ins else []
    gold = GOLD[number]
    if gold is None:
        ok = not found
    else:
        ok = any(p == gold[0] and gold[1] <= line <= gold[2] for p, line, _ in found)
    return {"issue": number, "ok": ok, "type": r.classification.type if r else None, "gold": gold, "found": found,
            "files_read": ins.files_read if ins else [], "file_hit": bool(gold and ins and gold[0] in ins.files_read),
            "tokens_in": ins.input_tokens if ins else 0, "tokens_out": ins.output_tokens if ins else 0}


def main() -> None:
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(run, GOLD))
    for row in rows:
        print(f"[{'O' if row['ok'] else 'X'}] #{row['issue']} ({row['type']}) 읽은 파일 {row['files_read']}")
        for path, line, note in row["found"]:
            print(f"      {path}:{line} {note}")
    pos = [r for r in rows if r["gold"]]
    neg = [r for r in rows if not r["gold"]]
    inspected = [r for r in rows if r["tokens_in"]]
    summary = {
        "location_hit": f"{sum(r['ok'] for r in pos)}/{len(pos)}",
        "file_selected": f"{sum(r['file_hit'] for r in pos)}/{len(pos)}",
        "correctly_empty": f"{sum(r['ok'] for r in neg)}/{len(neg)}",
        "avg_tokens_in": round(sum(r["tokens_in"] for r in inspected) / max(len(inspected), 1)),
        "avg_tokens_out": round(sum(r["tokens_out"] for r in inspected) / max(len(inspected), 1)),
    }
    print(json.dumps(summary, ensure_ascii=False))
    out = Path(__file__).resolve().parent / "results" / "inspect_eval.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
