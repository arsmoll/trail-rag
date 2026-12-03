"""离线重算汇总：用已落盘的逐题结果（含 hit_scores）按新口径重算指标，不重跑模型。

两种用途：
1. 只改拒答阈值时，不必重跑 86 题——答案与检索都没变，只有"拒/不拒"变了；
2. 评测集换了标注口径（v0.1 → v0.2 的 boundary 拆分）时，指标按新标签重算。

用法：
    python scripts/rescore.py results/C4_run5_final.json --eval data/eval/eval_set_v0.2.jsonl \
        --refuse 0.40 --rerank 0.08
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.eval import metrics as M  # noqa: E402


def load_labels(path: str) -> dict[str, dict]:
    return {json.loads(l)["id"]: json.loads(l)
            for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--eval", dest="eval_path", default="data/eval/eval_set_v0.2.jsonl")
    ap.add_argument("--refuse", type=float, default=None)
    ap.add_argument("--rerank", type=float, default=None)
    a = ap.parse_args()

    data = json.loads(Path(a.results).read_text(encoding="utf-8"))
    labels = load_labels(a.eval_path)
    rows = []
    flipped = []
    for r in data["results"]:
        lab = labels[r["id"]]
        scores = r["hit_scores"]
        top_vec = max((h["vec"] for h in scores), default=0.0)
        top_rr = max((h["rerank"] for h in scores), default=0.0)
        refused, reason = r["refused"], r.get("refuse_reason", "")
        if a.refuse is not None and a.rerank is not None and scores:
            refused = top_vec < a.refuse or top_rr < a.rerank
            reason = "" if not refused else f"重算：vec {top_vec:.3f} / rr {top_rr:.3f}"
        if refused != r["refused"]:
            flipped.append({"id": r["id"], "was": r["refused"], "now": refused,
                            "question": r["question"], "vec": round(top_vec, 3), "rr": round(top_rr, 3)})
        rows.append({
            "id": r["id"], "type": r["type"], "must_refuse": lab["must_refuse"],
            "boundary_kind": lab.get("boundary_kind", ""),
            "refused": refused, "answer": r.get("answer") or "",
            # 新判为拒答的条目不再有答案，引用计数必须清零，否则会虚高
            "cite_pass": 0 if refused else r.get("cite_pass", 0),
            "cite_weak": 0 if refused else r.get("cite_weak", 0),
            "cite_fail": 0 if refused else r.get("cite_fail", 0),
            "latency_ms": r["latency_ms"],
            "gold_docs": lab["gold_docs"], "top5": r["top5"],
            "tokens": r.get("tokens", 0),
        })

    answerable = [x for x in rows if x["gold_docs"]]
    summary = {
        "source": a.results, "eval_set": a.eval_path, "n": len(rows),
        "recall@5": round(M.recall_at_k([x["top5"] for x in answerable],
                                        [x["gold_docs"] for x in answerable]), 4),
        "mrr@5": round(M.mrr([x["top5"] for x in answerable],
                             [x["gold_docs"] for x in answerable]), 4),
        **{k: round(v, 4) for k, v in M.refuse_metrics(rows).items()},
        **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in M.citation_stats(rows).items()},
        "p95_latency_ms": round(M.p95([x["latency_ms"] for x in rows]), 1),
        "avg_tokens": round(sum(x["tokens"] for x in rows) / max(len(rows), 1), 1),
        "flipped_count": len(flipped),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("\n判据变化导致的翻转：")
    for f in flipped:
        print(f"  {f['id']} {f['question'][:26]} was_refused={f['was']} -> {f['now']} "
              f"(vec {f['vec']} / rr {f['rr']})")
    out = Path(a.results).with_name(Path(a.results).stem + "_rescored.json")
    out.write_text(json.dumps({"summary": summary, "flipped": flipped, "rows": rows},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已写入 {out}")


if __name__ == "__main__":
    main()
