"""공개 저장소의 실제 이슈로 유형 분류를 측정한다 (비용 발생).

  python eval/public_eval.py --collect     # 평가 대상 목록을 새로 뽑아 eval/public_set.csv에 저장
  python eval/public_eval.py               # 측정

정답은 각 저장소 관리자가 붙인 유형 라벨이다. 이슈 본문은 저장소에 담지 않고 실행할 때
GitHub에서 읽어 eval/.cache/에 보관한다. 우선순위와 영역 라벨은 저장소마다 체계가 달라 재지 않는다.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from github import Auth, Github  # noqa: E402

from issuepilot.adapters.outbound.github_tracker import github_token  # noqa: E402
from issuepilot.bootstrap import build_classifier  # noqa: E402
from issuepilot.config import load_settings  # noqa: E402
from issuepilot.domain import policy  # noqa: E402
from issuepilot.domain.models import IssueInput, RepoContext  # noqa: E402

SET_PATH = ROOT / "eval" / "public_set.csv"
CACHE = ROOT / "eval" / ".cache" / "public_issues.json"
# (저장소, 그 저장소의 유형 라벨, 우리 유형, 뽑을 건수). 합계 70건
SOURCES = [
    ("streamlit/streamlit", "type:bug", "bug", 12), ("streamlit/streamlit", "type:enhancement", "feature", 12),
    ("streamlit/streamlit", "type:docs", "docs", 6), ("streamlit/streamlit", "type:question", "question", 5),
    ("pandas-dev/pandas", "Bug", "bug", 12), ("pandas-dev/pandas", "Enhancement", "feature", 11),
    ("pandas-dev/pandas", "Docs", "docs", 6), ("pandas-dev/pandas", "Usage Question", "question", 6),
]
TYPE_LABELS = {label for _, label, _, _ in SOURCES} | {"type:regression"}
CTX_LABELS = ["bug", "feature", "question", "docs", "P0", "P1", "P2"]


def collect(gh: Github) -> None:
    """유형 라벨이 정확히 하나 붙은 닫힌 이슈를 최근 생성 순으로 뽑는다."""
    rows = []
    for repo, label, gold, n in SOURCES:
        query = f'repo:{repo} is:issue is:closed label:"{label}"'
        picked = 0
        for issue in gh.search_issues(query, sort="created", order="desc"):
            names = {l.name for l in issue.labels}
            if len(names & TYPE_LABELS) != 1 or not (issue.body or "").strip():
                continue   # 유형 라벨이 둘 이상이면 정답이 모호하다
            rows.append({"repo": repo, "number": issue.number, "gold_type": gold, "source_label": label})
            picked += 1
            if picked == n:
                break
    with open(SET_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["repo", "number", "gold_type", "source_label"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)}건 저장: {SET_PATH.relative_to(ROOT)}")


def load_issues(gh: Github, rows: list[dict]) -> dict[str, dict]:
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    for row in rows:
        key = f"{row['repo']}#{row['number']}"
        if key not in cache:
            issue = gh.get_repo(row["repo"]).get_issue(int(row["number"]))
            cache[key] = {"title": issue.title, "body": issue.body or ""}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return cache


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true")
    args = ap.parse_args()
    gh = Github(auth=Auth.Token(github_token()))
    if args.collect:
        collect(gh)
        return
    with open(SET_PATH, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    issues = load_issues(gh, rows)
    classifier = build_classifier()

    def predict(row: dict) -> dict:
        text = issues[f"{row['repo']}#{row['number']}"]
        ctx = RepoContext(repo=row["repo"], available_labels=CTX_LABELS, top_level_dirs=[])
        issue = IssueInput(number=int(row["number"]), title=text["title"], body=text["body"], author="public",
                           created_at="2026-01-01T00:00:00+00:00")
        try:
            raw, usage = classifier.classify(issue, ctx, [])
        except Exception as e:  # noqa: BLE001
            return {**row, "pred": None, "error": type(e).__name__}
        c = policy.normalize(raw, ctx, [])
        return {**row, "pred": c.type, "priority": c.priority, "summary": c.summary_ko, "chars": len(text["body"]),
                "truncated": usage.truncated, "tokens_in": usage.input_tokens, "tokens_out": usage.output_tokens,
                "latency_ms": usage.latency_ms}

    with ThreadPoolExecutor(4) as pool:
        preds = list(pool.map(predict, rows))
    done = [p for p in preds if p["pred"]]
    correct = sum(p["pred"] == p["gold_type"] for p in done)
    by_repo, by_type, confusion = Counter(), Counter(), Counter()
    for p in done:
        ok = p["pred"] == p["gold_type"]
        by_repo[(p["repo"], ok)] += 1
        by_type[(p["gold_type"], ok)] += 1
        if not ok:
            confusion[(p["gold_type"], p["pred"])] += 1
    summary = {
        "model": load_settings().model, "n": len(rows), "failed": len(rows) - len(done),
        "type_acc": correct / len(rows),
        "by_repo": {r: f"{by_repo[(r, True)]}/{by_repo[(r, True)] + by_repo[(r, False)]}"
                    for r in sorted({p['repo'] for p in done})},
        "by_gold_type": {t: f"{by_type[(t, True)]}/{by_type[(t, True)] + by_type[(t, False)]}"
                         for t in ["bug", "feature", "question", "docs"]},
        "confusion_gold_to_pred": {f"{g}->{p}": n for (g, p), n in confusion.most_common()},
        "truncated": sum(p["truncated"] for p in done),
        "avg_tokens_in": round(sum(p["tokens_in"] for p in done) / max(len(done), 1)),
        "avg_latency_s": round(sum(p["latency_ms"] for p in done) / max(len(done), 1) / 1000, 1),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    for p in preds:
        if p["pred"] != p["gold_type"]:
            note = p.get("summary", p.get("error"))
            print(f"  X {p['repo']}#{p['number']} 정답 {p['gold_type']} 예측 {p['pred']}  {note}")
    name = f"{datetime.now():%Y-%m-%d_%H%M%S}_public_{summary['model'].removeprefix('claude-')}.json"
    out = ROOT / "eval" / "results" / name
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "preds": preds}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
