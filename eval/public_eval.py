"""공개 저장소의 실제 이슈로 유형 분류를 측정한다 (비용 발생).

  python eval/public_eval.py --collect                       # 검증용(test) 100건을 목록에 추가
  python eval/public_eval.py --split dev  --evidence none    # 유사 이슈 없이
  python eval/public_eval.py --split test --evidence similar # 유사 이슈를 주되 라벨은 가림
  python eval/public_eval.py --split test --evidence labels  # 유사 이슈와 관리자 라벨

정답은 각 저장소 관리자가 붙인 유형 라벨이다. 이슈 본문은 저장소에 담지 않고 실행할 때
GitHub에서 읽어 eval/.cache/에 보관한다. 우선순위와 영역 라벨은 저장소마다 체계가 달라 재지 않는다.

분할: dev 70건은 실험 #7에서 이미 결과를 본 이슈라 프롬프트 조정에 쓰고, test 100건은
조정이 끝난 뒤에만 측정한다. 유사 이슈 후보는 "대상 이슈가 올라온 시점에 이미 닫혀 있던 이슈"로
한정한다. 그 뒤에 붙은 라벨을 근거로 쓰면 실제 운영에서는 볼 수 없는 정보가 새어 들어간다.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from github import Auth, Github  # noqa: E402

from issuepilot.adapters.outbound.fastembed_embedder import FastEmbedEmbedder  # noqa: E402
from issuepilot.adapters.outbound.github_tracker import github_token  # noqa: E402
from issuepilot.application.similarity import EmbeddingSimilarityFinder  # noqa: E402
from issuepilot.bootstrap import build_classifier  # noqa: E402
from issuepilot.config import load_settings  # noqa: E402
from issuepilot.domain import policy  # noqa: E402
from issuepilot.domain.models import ExistingIssue, IssueInput, RepoContext  # noqa: E402

SET_PATH = ROOT / "eval" / "public_set.csv"
CACHE_DIR = ROOT / "eval" / ".cache"
FIELDS = ["repo", "number", "gold_type", "source_label", "split"]
# (저장소, 그 저장소의 유형 라벨, 우리 유형, dev 건수, test 건수)
SOURCES = [
    ("streamlit/streamlit", "type:bug", "bug", 12, 18), ("streamlit/streamlit", "type:enhancement", "feature", 12, 15),
    ("streamlit/streamlit", "type:docs", "docs", 6, 8), ("streamlit/streamlit", "type:question", "question", 5, 9),
    ("pandas-dev/pandas", "Bug", "bug", 12, 18), ("pandas-dev/pandas", "Enhancement", "feature", 11, 15),
    ("pandas-dev/pandas", "Docs", "docs", 6, 8), ("pandas-dev/pandas", "Usage Question", "question", 6, 9),
]
TYPE_LABELS = {label for _, label, _, _, _ in SOURCES} | {"type:regression"}
CTX_LABELS = ["bug", "feature", "question", "docs", "P0", "P1", "P2"]
POOL_SIZE = 100
SEARCH_PAUSE = 2.2   # 검색 API는 분당 30회


def read_set() -> list[dict]:
    with open(SET_PATH, encoding="utf-8") as f:
        return [{"split": "dev", **row} for row in csv.DictReader(f)]


def collect(gh: Github) -> None:
    """이미 있는 목록(dev) 뒤에, 같은 기준으로 더 오래된 이슈를 test로 추가한다."""
    rows = [r for r in read_set() if r["split"] == "dev"]
    seen = {(r["repo"], int(r["number"])) for r in rows}
    for repo, label, gold, _, n_test in SOURCES:
        picked = 0
        for issue in gh.search_issues(f'repo:{repo} is:issue is:closed label:"{label}"', sort="created", order="desc"):
            names = {l.name for l in issue.labels}
            if (repo, issue.number) in seen or len(names & TYPE_LABELS) != 1 or not (issue.body or "").strip():
                continue   # 유형 라벨이 둘 이상이면 정답이 모호하다
            rows.append({"repo": repo, "number": issue.number, "gold_type": gold, "source_label": label,
                         "split": "test"})
            picked += 1
            if picked == n_test:
                break
        time.sleep(SEARCH_PAUSE)
    with open(SET_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(Counter((r["split"], r["gold_type"]) for r in rows))


def cached(name: str) -> tuple[dict, Path]:
    path = CACHE_DIR / name
    return (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}), path


def load_issues(gh: Github, rows: list[dict]) -> dict[str, dict]:
    cache, path = cached("public_issues.json")
    for row in rows:
        key = f"{row['repo']}#{row['number']}"
        if "created_at" not in cache.get(key, {}):
            issue = gh.get_repo(row["repo"]).get_issue(int(row["number"]))
            cache[key] = {"title": issue.title, "body": issue.body or "", "created_at": issue.created_at.isoformat()}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return cache


def load_pools(gh: Github, rows: list[dict], issues: dict[str, dict]) -> dict[str, list[dict]]:
    """대상 이슈마다, 그 이슈가 올라오기 전에 이미 닫혀 있던 이슈를 최근 생성 순으로 100건."""
    cache, path = cached("public_pools.json")
    for row in rows:
        key = f"{row['repo']}#{row['number']}"
        if key in cache:
            continue
        stamp = issues[key]["created_at"][:19] + "Z"
        query = f"repo:{row['repo']} is:issue created:<{stamp} closed:<{stamp}"
        pool = []
        for found in gh.search_issues(query, sort="created", order="desc"):
            pool.append({"number": found.number, "title": found.title, "body": (found.body or "")[:2000],
                         "labels": [l.name for l in found.labels]})
            if len(pool) == POOL_SIZE:
                break
        cache[key] = pool
        path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        print(f"pool {key}: {len(pool)}건", flush=True)
        time.sleep(SEARCH_PAUSE)
    return cache


class CachedEmbedder:
    def __init__(self, inner) -> None:
        self._inner, self._cache = inner, {}

    def embed(self, texts: list[str]) -> list[list[float]]:
        new = [t for t in dict.fromkeys(texts) if t not in self._cache]
        if new:
            self._cache.update(zip(new, self._inner.embed(new), strict=True))
        return [self._cache[t] for t in texts]


class PoolCatalog:
    def __init__(self, pool: list[dict]) -> None:
        self._pool = pool

    def list_existing(self, exclude_number: int, limit: int) -> list[ExistingIssue]:
        return [ExistingIssue(number=p["number"], title=p["title"], body=p["body"], state="closed",
                              labels=p["labels"]) for p in self._pool if p["number"] != exclude_number][:limit]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true")
    ap.add_argument("--split", choices=["dev", "test"], default="dev")
    ap.add_argument("--evidence", choices=["none", "similar", "labels"], default="none")
    ap.add_argument("--note", default="")
    args = ap.parse_args()
    gh = Github(auth=Auth.Token(github_token()), per_page=100)
    if args.collect:
        collect(gh)
        return
    rows = [r for r in read_set() if r["split"] == args.split]
    issues = load_issues(gh, rows)
    settings = load_settings()
    similar_by_key: dict[str, list] = {}
    if args.evidence != "none":
        pools = load_pools(gh, rows, issues)
        embedder = CachedEmbedder(FastEmbedEmbedder(settings.embed_model, settings.embed_cache_dir))
        for row in rows:
            key = f"{row['repo']}#{row['number']}"
            target = IssueInput(number=int(row["number"]), title=issues[key]["title"], body=issues[key]["body"],
                                author="public", created_at=issues[key]["created_at"])
            found = EmbeddingSimilarityFinder(
                PoolCatalog(pools[key]), embedder, top_k=settings.similar_top_k,
                min_similarity=settings.similar_min_similarity, pool_size=POOL_SIZE).find_similar(target)
            if args.evidence == "similar":
                found = [s.model_copy(update={"labels": []}) for s in found]
            similar_by_key[key] = found
    classifier = build_classifier(settings)

    def predict(row: dict) -> dict:
        key = f"{row['repo']}#{row['number']}"
        text, similar = issues[key], similar_by_key.get(key, [])
        ctx = RepoContext(repo=row["repo"], available_labels=CTX_LABELS, top_level_dirs=[])
        issue = IssueInput(number=int(row["number"]), title=text["title"], body=text["body"], author="public",
                           created_at=text["created_at"])
        try:
            raw, usage = classifier.classify(issue, ctx, similar)
        except Exception as e:  # noqa: BLE001
            return {**row, "pred": None, "error": type(e).__name__}
        c = policy.normalize(raw, ctx, similar)
        return {**row, "pred": c.type, "summary": c.summary_ko, "truncated": usage.truncated,
                "similar": [{"number": s.number, "similarity": s.similarity, "labels": s.labels} for s in similar],
                "duplicates": [d.number for d in c.duplicates if d.is_duplicate],
                "tokens_in": usage.input_tokens, "tokens_out": usage.output_tokens, "latency_ms": usage.latency_ms}

    with ThreadPoolExecutor(4) as pool:
        preds = list(pool.map(predict, rows))
    done = [p for p in preds if p["pred"]]
    by_type, confusion = Counter(), Counter()
    for p in done:
        by_type[(p["gold_type"], p["pred"] == p["gold_type"])] += 1
        if p["pred"] != p["gold_type"]:
            confusion[(p["gold_type"], p["pred"])] += 1
    pred_bug = sum(p["pred"] == "bug" for p in done)
    gold_bug = sum(p["gold_type"] == "bug" for p in rows)
    hit_bug = by_type[("bug", True)]
    summary = {
        "model": settings.model, "split": args.split, "evidence": args.evidence, "note": args.note,
        "n": len(rows), "failed": len(rows) - len(done),
        "type_acc": sum(p["pred"] == p["gold_type"] for p in done) / len(rows),
        "bug_precision": hit_bug / pred_bug if pred_bug else 0.0, "bug_recall": hit_bug / gold_bug,
        "bug_counts": {"hit": hit_bug, "predicted": pred_bug, "gold": gold_bug},
        "by_gold_type": {t: f"{by_type[(t, True)]}/{by_type[(t, True)] + by_type[(t, False)]}"
                         for t in ["bug", "feature", "question", "docs"]},
        "confusion_gold_to_pred": {f"{g}->{p}": n for (g, p), n in confusion.most_common()},
        "with_label_evidence": sum(any(s["labels"] for s in p.get("similar", [])) for p in done),
        "avg_tokens_in": round(sum(p["tokens_in"] for p in done) / max(len(done), 1)),
        "avg_latency_s": round(sum(p["latency_ms"] for p in done) / max(len(done), 1) / 1000, 1),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    for p in preds:
        if p["pred"] != p["gold_type"]:
            note = p.get("summary", p.get("error"))
            print(f"  X {p['repo']}#{p['number']} 정답 {p['gold_type']} 예측 {p['pred']}  {note}")
    name = (f"{datetime.now():%Y-%m-%d_%H%M%S}_public-{args.split}-{args.evidence}_"
            f"{settings.model.removeprefix('claude-')}.json")
    out = ROOT / "eval" / "results" / name
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "preds": preds}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
