"""消融汇总：把 results/ablation_*.json 压成一张表 + 一份 markdown。

指标口径与 src/eval/run_eval.py 完全一致（直接复用 metrics 模块）。
关键处理：未开校验的档位（C0–C3、C4g）不产生角标，引用准确率记 N/A，不记 0。

用法：
    python scripts/ablation_report.py                 # 读 results/ablation_{档}.json
    python scripts/ablation_report.py --passes 1 2    # 两遍取均值与极差
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.config import ABLATION
from src.eval import metrics as M

ORDER = ["C0", "C1", "C2", "C3", "C4v", "C4g", "C4"]
FIELDS = ["use_parent_child", "use_bm25", "use_rerank", "use_verify", "use_guard"]
LABEL = {"use_parent_child": "P", "use_bm25": "B", "use_rerank": "R",
         "use_verify": "V", "use_guard": "G"}


def load(config: str, suffix: str) -> dict | None:
    p = Path(f"results/ablation_{config}{suffix}.json")
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def summarize(payload: dict) -> dict:
    rows = payload["results"]
    ans = [r for r in rows if r["gold_docs"]]
    cite = M.citation_stats(rows)
    out = {
        "recall": M.recall_at_k([r["top5"] for r in ans], [r["gold_docs"] for r in ans]),
        "mrr": M.mrr([r["top5"] for r in ans], [r["gold_docs"] for r in ans]),
        **M.refuse_metrics(rows),
        "cite_pass": cite["cite_pass"],
        "cite_weak": cite["cite_weak"],
        "cite_fail": cite["cite_fail"],
        "cite_total": cite["cite_total"],
        "cite_acc": cite["citation_accuracy"] if cite["cite_total"] else None,
        "p95": M.p95([r["latency_ms"] for r in rows]),
        "elapsed": payload["summary"].get("elapsed_s"),
        "by_type": {},
    }
    for t in ("fact", "multi_hop", "boundary"):
        g = [r for r in rows if r["type"] == t and r["gold_docs"]]
        out["by_type"][t] = M.recall_at_k([r["top5"] for r in g], [r["gold_docs"] for r in g])
    return out


def fmt(v, nd=4):
    if v is None:
        return "N/A"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--passes", nargs="+", default=[""])
    ap.add_argument("--out", default="results/ablation_summary.md")
    args = ap.parse_args()

    rows: dict[str, dict] = {}
    for c in ORDER:
        rounds = [summarize(p) for p in (load(c, s) for s in args.passes) if p]
        if not rounds:
            continue
        merged = {}
        for k in ("recall", "mrr", "false_refuse_rate", "refuse_rate",
                  "gap_answer_rate", "cite_acc", "p95", "elapsed"):
            vals = [r[k] for r in rounds if r.get(k) is not None]
            merged[k] = sum(vals) / len(vals) if vals else None
            if len(vals) > 1:
                merged[k + "_range"] = max(vals) - min(vals)
        merged["cite_total"] = rounds[0]["cite_total"]
        merged["cite_fail"] = rounds[0]["cite_fail"]
        merged["rounds"] = len(rounds)
        merged["by_type"] = rounds[0]["by_type"]
        rows[c] = merged

    lines = ["| 档位 | 开关 | Recall@5 | MRR@5 | 引用准确率 | 误拒率 | 拒答率 | 北极星 | P95 | 总耗时 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for c, s in rows.items():
        sw = "+".join(LABEL[f] for f in FIELDS if ABLATION[c][f]) or "—"
        star = (s["cite_acc"] * (1 - s["false_refuse_rate"])
                if s["cite_acc"] is not None else None)
        s["north_star"] = star
        lines.append(
            f"| {c} | {sw} | {fmt(s['recall'])} | {fmt(s['mrr'])} | "
            f"{fmt(s['cite_acc'])} | {fmt(s['false_refuse_rate'])} | "
            f"{fmt(s['refuse_rate'], 2)} | {fmt(star, 3)} | {s['p95'] / 1000:.1f}s | "
            f"{fmt(s['elapsed'], 0)}s |")
    table = "\n".join(lines)

    detail = ["| 档位 | fact | multi_hop | boundary | 引用 pass/weak/fail |",
              "|---|---|---|---|---|"]
    for c, s in rows.items():
        detail.append(f"| {c} | {fmt(s['by_type'].get('fact'))} | {fmt(s['by_type'].get('multi_hop'))} "
                      f"| {fmt(s['by_type'].get('boundary'))} | {s['cite_total']} / "
                      f"{s['cite_fail']} fail |")

    text = (f"# 消融汇总（{args.passes} 遍）\n\n{table}\n\n## 分层 Recall@5\n\n"
            + "\n".join(detail) + "\n")
    Path(args.out).write_text(text, encoding="utf-8")
    print(table)
    print()
    print(text.split("## 分层")[1].strip())
    print(f"\n已写入 {args.out}")


if __name__ == "__main__":
    main()
