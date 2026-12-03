"""只测检索层的回归：不解码、不调大模型，几分钟跑完 128 题。

为什么单独做：Recall@5 / MRR 只由检索层决定，生成层不参与。
E051 这类"文档没进 top5"的问题用这个脚本验证即可，不必每个问题都花 30–60 秒生成。
逐题仍复用了 run_eval 的真实取数路径（dual_search + 同一个 Retriever 与同一份 cfg）。

用法：
    python scripts/eval_retrieval_only.py --config C4 --out results/C4_run9_retrieval_only.json
"""
from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import cfg as default_cfg  # noqa: E402
from src.eval import metrics as M  # noqa: E402
from src.retrieval.rewrite import dual_search, rewrite_query  # noqa: E402
from src.retrieval.search import Retriever  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="C4")
    ap.add_argument("--eval", default="data/eval/eval_set_v1.0.jsonl")
    ap.add_argument("--out", default="results/C4_run9_retrieval_only.json")
    ap.add_argument("--no-rewrite", action="store_true",
                    help="跳过改写（改写要调大模型，会慢十几倍）")
    args = ap.parse_args()

    cfg = default_cfg.with_preset(args.config)
    cases = [json.loads(l) for l in (ROOT / args.eval).read_text(encoding="utf-8").splitlines() if l.strip()]
    retriever = Retriever(cfg)
    warm = retriever.warmup()
    print(f"[warmup] {warm['total_ms'] / 1000:.1f}s", flush=True)

    llm = None
    if not args.no_rewrite:
        from src.generation.llm import OpenAICompatLLM
        llm = OpenAICompatLLM(cfg)

    rows, t_all = [], time.time()
    for i, c in enumerate(cases, 1):
        if c["type"] in ("spec",):
            rows.append({"id": c["id"], "type": c["type"], "gold_docs": c["gold_docs"], "top5": []})
            continue
        if c["type"] == "colloquial" and llm is not None:
            rw = rewrite_query(c["question"], c.get("history"), llm)
            hits, _ = dual_search(c["question"], rw, retriever, None, cfg)
        else:
            hits, _ = retriever.search(c["question"], None, cfg)
        rows.append({"id": c["id"], "type": c["type"], "gold_docs": c["gold_docs"],
                     "top5": [h.doc_id for h in hits][:5],
                     "top5_scores": [round(h.rerank_score, 4) for h in hits][:5]})
        if i % 10 == 0:
            print(f"  {i}/{len(cases)}  {(time.time() - t_all):.0f}s", flush=True)

    answerable = [r for r in rows if r["gold_docs"]]
    groups = defaultdict(list)
    for r in rows:
        groups[r["type"]].append(r)
    by_type = {}
    for t, rs in groups.items():
        g = [r for r in rs if r["gold_docs"]]
        if not g:
            continue
        by_type[t] = {
            "n": len(rs),
            "recall@5": round(M.recall_at_k([r["top5"] for r in g], [r["gold_docs"] for r in g]), 4),
            "mrr@5": round(M.mrr([r["top5"] for r in g], [r["gold_docs"] for r in g]), 4),
            "missed_ids": [r["id"] for r in g
                           if not set(r["gold_docs"]) & set(r["top5"])],
        }
    summary = {
        "config": args.config, "n": len(rows), "answerable": len(answerable),
        "recall@5": round(M.recall_at_k([r["top5"] for r in answerable], [r["gold_docs"] for r in answerable]), 4),
        "mrr@5": round(M.mrr([r["top5"] for r in answerable], [r["gold_docs"] for r in answerable]), 4),
        "by_type": by_type,
        "note": "只跑检索层；改写用真实模型，生成与引用校验未参与，因此不含 citation/refuse 指标。",
        "elapsed_s": round(time.time() - t_all, 1),
    }
    (ROOT / args.out).write_text(json.dumps({"summary": summary, "results": rows},
                                            ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
