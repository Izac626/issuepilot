"""IssuePilot 대시보드. 평가 결과의 추이와 분류 로그의 분포를 보여 준다.

  pip install -e ".[dashboard]"
  streamlit run dashboard/app.py

읽는 파일: eval/results/*.json (평가 스크립트 출력), data/pilot_log.jsonl (분류 로그).
둘 다 로컬 파일이며 외부로 보내지 않는다.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "eval" / "results"
LOG = ROOT / "data" / "pilot_log.jsonl"
METRICS = {
    "type_acc": ("유형 정확도", 0.80), "priority_acc": ("우선순위 정확도", 0.70), "label_f1": ("영역 라벨 F1", 0.70),
    "missing_f1": ("누락 정보 F1", 0.80), "dup_precision": ("중복 정밀도", 0.90), "dup_recall": ("중복 재현율", 0.70),
    "assignee_acc": ("담당자 일치율", 0.80),
}


def load_runs() -> pd.DataFrame:
    """평가 결과 파일을 한 줄씩의 표로 만든다. 반복 측정은 평균을 낸다."""
    rows = []
    for path in sorted(RESULTS.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if "runs" not in data:
            continue   # 공개 이슈 평가, 코드 확인 평가는 형식이 다르다
        metrics = pd.DataFrame([r["metrics"] for r in data["runs"]]).mean(numeric_only=True)
        stamp = path.name[:10] + " " + path.name[11:13] + ":" + path.name[13:15]
        rows.append({"측정 시각": stamp, "분할": data["split"], "모델": data.get("model", "claude-opus-5-5"),
                     "반복": len(data["runs"]), "메모": data.get("note", ""), **metrics.to_dict()})
    return pd.DataFrame(rows)


def load_log() -> pd.DataFrame:
    if not LOG.exists():
        return pd.DataFrame()
    rows = []
    for line in LOG.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        c = r["classification"]
        rows.append({
            "이슈": r["issue"]["number"], "제목": r["issue"]["title"], "유형": c["type"], "우선순위": c["priority"],
            "영역": ", ".join(c["labels"]), "중복 판정": sum(d["is_duplicate"] for d in c["duplicates"]),
            "누락 정보": len(c["missing_info"]), "모델": r["model"], "지연(초)": r["latency_ms"] / 1000,
            "입력 토큰": r["input_tokens"], "출력 토큰": r["output_tokens"]})
    return pd.DataFrame(rows)


st.set_page_config(page_title="IssuePilot 대시보드", layout="wide")
st.title("IssuePilot 대시보드")
tab_eval, tab_log = st.tabs(["평가 추이", "분류 로그"])

with tab_eval:
    runs = load_runs()
    if runs.empty:
        st.info("eval/results/ 에 평가 결과가 없습니다. `make eval`로 측정하세요.")
    else:
        names = {"test": "검증용", "train": "개발용"}
        split = st.radio("분할", list(names), horizontal=True, format_func=names.get)
        shown = runs[runs["분할"] == split].reset_index(drop=True)
        if shown.empty:
            st.info("이 분할의 측정 결과가 없습니다.")
        else:
            latest = shown.iloc[-1]
            st.caption(f"가장 최근 측정: {latest['측정 시각']} · {latest['모델']} · {int(latest['반복'])}회 평균")
            for col, (key, (name, goal)) in zip(st.columns(len(METRICS)), METRICS.items(), strict=True):
                value = latest[key]
                col.metric(name, f"{value:.2f}", f"목표 {goal:.2f} {'충족' if value >= goal else '미달'}",
                           delta_color="normal" if value >= goal else "inverse")
            st.subheader("측정별 지표")
            chosen = st.multiselect("지표", list(METRICS), default=["type_acc", "priority_acc", "missing_f1"],
                                    format_func=lambda k: METRICS[k][0])
            if chosen:
                chart = shown.assign(측정=shown["측정 시각"] + " " + shown["모델"].str.replace("claude-", ""))
                st.line_chart(chart.set_index("측정")[chosen].rename(columns={k: METRICS[k][0] for k in chosen}))
            table = shown[["측정 시각", "모델", "반복", *METRICS, "cost_per_issue_usd", "latency_s", "메모"]]
            st.dataframe(table.rename(columns={**{k: v[0] for k, v in METRICS.items()},
                                               "cost_per_issue_usd": "건당 비용($)", "latency_s": "건당 지연(초)"}),
                         hide_index=True, width="stretch")

with tab_log:
    log = load_log()
    if log.empty:
        st.info("data/pilot_log.jsonl 이 없습니다. 이슈를 한 번 분석하면 기록됩니다.")
    else:
        a, b, c, d = st.columns(4)
        a.metric("분석 건수", len(log))
        b.metric("평균 지연", f"{log['지연(초)'].mean():.1f}초")
        c.metric("중복으로 판정한 이슈", int((log["중복 판정"] > 0).sum()))
        d.metric("정보를 요청한 이슈", int((log["누락 정보"] > 0).sum()))
        left, right = st.columns(2)
        left.subheader("유형")
        left.bar_chart(log["유형"].value_counts())
        right.subheader("우선순위")
        right.bar_chart(log["우선순위"].value_counts().reindex(["P0", "P1", "P2"]).fillna(0))
        st.subheader("최근 분석")
        st.dataframe(log.iloc[::-1], hide_index=True, width="stretch")
