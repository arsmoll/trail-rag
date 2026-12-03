"""合并 86 题主集与新增 42 题的真实结果；保留分批跑 provenance，不伪装成一次连续跑。"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from src.eval import metrics as M

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ["results/C4_run9_meta_embed.json", "results/spec24_v2.json", "results/colloquial18_v4.json"]
OUT = ROOT / "results" / "C4_128_combined_v2.json"


def main():
    results = []
    for name in INPUTS:
        results.extend(json.loads((ROOT / name).read_text(encoding="utf-8"))["results"])
    assert len(results) == 128, len(results)
    assert len({r["id"] for r in results}) == 128
    answerable = [r for r in results if r["gold_docs"]]
    groups = defaultdict(list)
    for r in results:
        groups[r["type"]].append(r)
    by_type = {}
    for t, rs in groups.items():
        g = [r for r in rs if r["gold_docs"]]
        by_type[t] = {"n": len(rs),
                      "recall@5": round(M.recall_at_k([r["top5"] for r in g], [r["gold_docs"] for r in g]), 4) if g else None,
                      "citation_accuracy": round(M.citation_stats(rs)["citation_accuracy"], 4),
                      "refused": sum(r["refused"] for r in rs)}
    by_type["spec"]["spec_accuracy"] = round(M.spec_stats(groups["spec"])["spec_accuracy"], 4)
    summary = {
        "config": "C4", "n": 128,
        "recall@5": round(M.recall_at_k([r["top5"] for r in answerable], [r["gold_docs"] for r in answerable]), 4),
        "mrr@5": round(M.mrr([r["top5"] for r in answerable], [r["gold_docs"] for r in answerable]), 4),
        **{k: round(v, 4) if isinstance(v, float) else v for k, v in M.refuse_metrics(results).items()},
        **{k: round(v, 4) if isinstance(v, float) else v for k, v in M.citation_stats(results).items()},
        **{k: round(v, 4) if isinstance(v, float) else v for k, v in M.spec_stats(results).items()},
        "by_type": by_type,
        "provenance": INPUTS,
        "latency_note": "三批在不同机器负载下运行，不汇总 P95，不将跨批延迟作横向比较。",
    }
    OUT.write_text(json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
